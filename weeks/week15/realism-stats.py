# -*- coding: utf-8 -*-
"""第 15 周真实化分布档（--realism）统计复核。

连 milktea_shop_history 只读查询，验证 P0 五项：
  1. 日订单量波动（CV ≈ 12%）、增长趋势、周五小高峰
  2. 下单时段连续分布（无真空带）
  3. 商品长尾份额与季节系数
  4. 会员池 1000 人 / 会员单占 50% / 渐进注册 / 手机号散列
  5. 优惠券按月持续发放 + 积分兑换 REDEEM 流水

用法：python weeks/week15/realism-stats.py
"""
import pyodbc
import pandas as pd

CS = ("DRIVER={ODBC Driver 17 for SQL Server};SERVER=.\\SQLEXPRESS;"
      "DATABASE=milktea_shop_history;Trusted_Connection=yes;"
      "Encrypt=yes;TrustServerCertificate=yes")
cn = pyodbc.connect(CS, autocommit=True)


def q(sql):
    return pd.read_sql(sql, cn)


orders = q("SELECT order_id,business_date,order_status,pay_status,member_id,coupon_id,"
           "discount_amount,order_time,cashier_id,amount_due,amount_paid FROM tbl_order_header")
details = q("SELECT order_id,product_id,qty,subtotal FROM tbl_order_detail")
products = q("SELECT product_id,product_name,category_id,product_status FROM tbl_product")
members = q("SELECT member_id,member_phone,member_name,register_date,points_balance FROM tbl_member")
coupons = q("SELECT coupon_id,member_id,source,status,valid_from,valid_to,used_time FROM tbl_coupon")
po = q("SELECT purchase_order_id,order_date,arrival_date,order_status FROM tbl_purchase_order")
pod = q("SELECT purchase_order_id,ingredient_id,qty_ordered,qty_received,unit_price FROM tbl_purchase_order_detail")
pts = q("SELECT point_type,COUNT(*) AS n,SUM(point_change) AS s FROM tbl_points_ledger GROUP BY point_type")
topping = q("SELECT od_t.order_detail_id, od_t.topping_id, od.product_id, p.category_id "
            "FROM tbl_order_detail_topping od_t "
            "JOIN tbl_order_detail od ON od.order_detail_id = od_t.order_detail_id "
            "JOIN tbl_product p ON p.product_id = od.product_id")
led = q("SELECT ledger_type,COUNT(*) AS n FROM tbl_stock_ledger GROUP BY ledger_type")

orders['d'] = pd.to_datetime(orders['business_date'])
orders['t'] = pd.to_datetime(orders['order_time'])
orders['date'] = orders['d'].dt.date

HOL = [("2025-10-01", "2025-10-07", "国庆"), ("2026-01-01", "2026-01-03", "元旦"),
       ("2026-02-16", "2026-02-22", "春节"), ("2026-04-04", "2026-04-06", "清明"),
       ("2026-05-01", "2026-05-05", "五一"), ("2026-06-19", "2026-06-21", "端午"),
       ("2026-09-25", "2026-09-27", "中秋")]


def hol(d):
    s = d.isoformat()
    for a, b, n in HOL:
        if a <= s <= b:
            return n
    return None


orders['hol'] = orders['date'].apply(hol)
orders['dow'] = orders['d'].dt.weekday  # 0=Mon
per_day = orders.groupby('date').size().rename('n')
per_day = per_day.reindex(pd.date_range('2025-10-01', '2026-09-30').date, fill_value=0)
wd = orders.groupby('date')['dow'].first().reindex(per_day.index)
holsr = orders.groupby('date')['hol'].first().reindex(per_day.index)

print("=" * 70)
print("A. 日订单量：波动 / 趋势 / 星期效应  （总单数 %d，%d 天）" % (len(orders), per_day.count()))
nonhol_work = per_day[(holsr.isna()) & (wd < 5)]
nonhol_weekend = per_day[(holsr.isna()) & (wd == 5)]
print("工作日（非节假日）日均 %.1f，std %.1f，CV %.1f%%，范围 %d–%d" % (
    nonhol_work.mean(), nonhol_work.std(), nonhol_work.std() / nonhol_work.mean() * 100,
    nonhol_work.min(), nonhol_work.max()))
print("周末（非节假日）日均 %.1f，std %.1f，CV %.1f%%，范围 %d–%d" % (
    nonhol_weekend.mean(), nonhol_weekend.std(), nonhol_weekend.std() / nonhol_weekend.mean() * 100,
    nonhol_weekend.min(), nonhol_weekend.max()))
dow_names = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
for i, nm in enumerate(dow_names):
    s = per_day[(holsr.isna()) & (wd == i)]
    print("  %s 日均 %.1f（%d 天）" % (nm, s.mean(), len(s)))
q1 = per_day.iloc[:91].mean()
q2 = per_day.iloc[91:182].mean()
q3 = per_day.iloc[182:273].mean()
q4 = per_day.iloc[273:].mean()
print("四季度日均：%.1f → %.1f → %.1f → %.1f（缓慢增长趋势）" % (q1, q2, q3, q4))

print("=" * 70)
print("B. 下单时间分布")
mins = orders['t'].dt.hour * 60 + orders['t'].dt.minute
print("分钟范围: %02d:%02d ~ %02d:%02d" % (mins.min() // 60, mins.min() % 60, mins.max() // 60, mins.max() % 60))
for h in range(10, 22):
    s = ((mins // 60) == h).sum()
    print("  %02d:00-%02d:59  %6d  %5.1f%%  %s" % (h, h, s, s / len(orders) * 100, "#" * int(s / len(orders) * 250)))
print("13:31-13:59 区间订单: %d" % int(((mins > 811) & (mins < 840)).sum()))
print("16:31-17:29 区间订单: %d" % int(((mins > 991) & (mins < 1050)).sum()))
print("09:00-09:59 订单: %d  21:56以后: %d" % (int(((mins >= 540) & (mins < 600)).sum()), int((mins > 1316).sum())))

print("=" * 70)
print("C. 商品销量份额")
cups = details.groupby('product_id')['qty'].sum().rename('cups').reset_index()
mer = cups.merge(products, on='product_id', how='left')
mer['share%'] = mer['cups'] / mer['cups'].sum() * 100
mer = mer.sort_values('cups', ascending=False)
print(mer[['product_id', 'product_name', 'cups', 'share%']].head(8).round(2).to_string(index=False))
print("...")
print(mer[['product_id', 'product_name', 'cups', 'share%']].tail(5).round(2).to_string(index=False))
onsale = mer[mer['product_status'] == 'ON_SALE']
print("在售 %d 个；份额 mean=%.2f%% std=%.2f%% min=%.2f%% max=%.2f%% top5 占比=%.1f%%" % (
    len(onsale), onsale['share%'].mean(), onsale['share%'].std(),
    onsale['share%'].min(), onsale['share%'].max(),
    onsale.sort_values('cups', ascending=False)['cups'].head(5).sum() / onsale['cups'].sum() * 100))
print("停售商品销量: %d" % int(mer[mer['product_status'] != 'ON_SALE']['cups'].sum()))

print("=" * 70)
print("D. 每单结构")
per_order_lines = details.groupby('order_id').size()
print("每单明细行数分布: " + ", ".join("%d行 %.1f%%" % (k, v / len(per_order_lines) * 100)
                                     for k, v in per_order_lines.value_counts().sort_index().items()))
print("明细 qty 分布: %s" % details['qty'].value_counts().to_dict())
print("有折扣订单: %d (%.2f%%)" % (int((orders['discount_amount'] > 0).sum()), (orders['discount_amount'] > 0).mean() * 100))
print("客单价 amount_paid 分位:", orders.groupby('order_id')['amount_paid'].first().quantile([.05, .25, .5, .75, .95]).round(2).to_dict())
print("加料 × 品类分布（是否与主饮相关）：")
top_names = {1: "珍珠", 2: "椰果", 3: "布丁", 4: "芋圆"}
tt = topping.copy()
tt['top_name'] = tt['topping_id'].map(top_names)
ct = pd.crosstab(tt['category_id'], tt['top_name'], normalize='index').round(2) * 100
print(ct.to_string())
print("加料份数: %d；加料率 %.1f%%" % (len(tt), len(tt) / len(details) * 100))

print("=" * 70)
print("E. 会员与复购")
mem_orders = orders[orders['member_id'].notna()]
print("会员订单占比: %.1f%%" % (len(mem_orders) / len(orders) * 100))
mo = mem_orders.groupby('member_id').size()
print("会员总数 %d；有单会员 %d；零单会员 %d" % (len(members), len(mo), len(members) - len(mo)))
print("有单会员人均单数 mean=%.1f std=%.1f min=%d max=%d" % (mo.mean(), mo.std(), mo.min(), mo.max()))
srt = mo.sort_values(ascending=False)
print("Top10%%(有单会员)订单占比: %.1f%%" % (srt.head(int(len(mo) * 0.1)).sum() / mo.sum() * 100))
print("会员手机号样例:", members['member_phone'].head(5).tolist(), "... 末位:", members['member_phone'].tail(2).tolist())
print("手机号 distinct: %d / %d" % (members['member_phone'].nunique(), len(members)))
print("会员姓名重复: %d 条" % int(members['member_name'].duplicated().sum()))
reg = pd.to_datetime(members['register_date']).dt.date
print("会员注册日期范围:", reg.min(), "~", reg.max(), "；窗口内新注册:", int((reg >= pd.Timestamp('2025-10-01').date()).sum()))
print("每月新注册: %s" % pd.Series(reg).apply(lambda x: x.strftime('%Y-%m')).value_counts().sort_index().to_dict())
print("会员积分余额: min=%d max=%d mean=%.0f" % (members['points_balance'].min(), members['points_balance'].max(), members['points_balance'].mean()))

print("=" * 70)
print("F. 状态 / 支付 / 优惠 / 积分")
print(orders.groupby(['order_status', 'pay_status']).size().to_string())
disc = orders[orders['discount_amount'] > 0].copy()
print("有折扣订单: %d (%.2f%%)，折扣总额 %.2f" % (len(disc), len(disc) / len(orders) * 100, disc['discount_amount'].sum()))
disc['ym'] = disc['d'].dt.to_period('M')
print("折扣订单按月份: %s" % disc['ym'].value_counts().sort_index().to_dict())
print("折扣订单月份种类数: %d / 12" % disc['ym'].nunique())
print("券状态:\n%s\n券总数: %d" % (coupons['status'].value_counts().to_string(), len(coupons)))
print("券 source:\n%s" % coupons['source'].value_counts().to_string())
print("券 valid_from 范围:", coupons['valid_from'].min(), "~", coupons['valid_from'].max())
print("积分流水:\n%s" % pts.to_string(index=False))
print("糖度 / 冰量 × 季节分布（是否季节化，行内占比 %）：")
specs = q("SELECT so.spec_code AS sugar_code, io.spec_code AS ice_code, MONTH(o.business_date) AS m "
          "FROM tbl_order_detail od JOIN tbl_order_header o ON o.order_id = od.order_id "
          "JOIN tbl_spec_option so ON so.spec_option_id = od.sugar_spec_id "
          "JOIN tbl_spec_option io ON io.spec_option_id = od.ice_spec_id")
specs['season'] = specs['m'].map(lambda x: '冬(12-2)' if x in (12, 1, 2) else ('夏(6-8)' if x in (6, 7, 8) else '过渡(3-5,9-11)'))
print("糖度：")
print((pd.crosstab(specs['season'], specs['sugar_code'], normalize='index') * 100).round(1).to_string())
print("冰量：")
print((pd.crosstab(specs['season'], specs['ice_code'], normalize='index') * 100).round(1).to_string())
print("库存流水:\n%s" % led.to_string(index=False))

print("=" * 70)
print("G. 采购与补货")
po['d'] = pd.to_datetime(po['order_date'])
podpd = po.groupby('order_date').size()
print("每日采购单数: mean=%.2f std=%.2f min=%d max=%d" % (podpd.mean(), podpd.std(), podpd.min(), podpd.max()))
print("采购单量: %d 明细量: %d 部分拒收率: %.2f%%" % (len(po), len(pod), (pod['qty_received'] < pod['qty_ordered']).sum() / len(pod) * 100))
print("采购单价 distinct(ingredient) 分布: %s" % pod.groupby('ingredient_id')['unit_price'].nunique().value_counts().to_dict())
print("采购单价 std(ingredient) 中位数: %.4f；最大 %.4f" % (
    pod.groupby('ingredient_id')['unit_price'].std().median(),
    pod.groupby('ingredient_id')['unit_price'].std().max()))
# 采购价缓慢上涨（通胀）：同一原料「后 90 天均价 / 前 90 天均价」
pod2 = pod.merge(po[['purchase_order_id', 'order_date']], on='purchase_order_id')
pod2['order_date'] = pd.to_datetime(pod2['order_date'])
dmin, dmax = pod2['order_date'].min(), pod2['order_date'].max()
early = pod2[pod2['order_date'] < dmin + pd.Timedelta(days=90)].groupby('ingredient_id')['unit_price'].mean()
late = pod2[pod2['order_date'] >= dmax - pd.Timedelta(days=90)].groupby('ingredient_id')['unit_price'].mean()
ratio = (late / early).dropna()
print("采购价 后90天/前90天 均价比值: 中位数 %.3f，区间 %.3f–%.3f（应 >1，含价格波动）" % (ratio.median(), ratio.min(), ratio.max()))
print("采购单状态:\n%s" % po['order_status'].value_counts().to_string())
gap = (pd.to_datetime(po['arrival_date']) - po['d']).dt.days
print("到货间隔(天): %s（NULL = 窗口末尾仍在途）" % gap.value_counts(dropna=False).to_dict())
