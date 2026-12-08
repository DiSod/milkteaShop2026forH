"""直连库用例（P1 补强）：不 mock、不 test_client，直接对真库跑三条。

背景：原有 58 条用例里，凡是用 ``test_client()`` + mock 掉 DAO 的，只能证明
"调用形状对"，证明不了 SQL 对、约束对、触发器对。本文件的三条用例：
每条都开真连接、跑真 SQL、断言真结果，并且**不提交**——退出时自动回滚，
跑完整库仍与基线一致。

  1. 区间汇总：过程 ``usp_sales_report`` 的结果，与测试内独立写的聚合对撞
     （过程算一套、测试另写一套，两边都对上才算对）
  2. 库存统一入口：``apply_movement`` 必须同时改结存和写流水，A6 恒等成立，
     回滚后结存复原
  3. 订单完成事务：``usp_complete_order`` 主路径真的把 READY 推到 COMPLETED
     并补 ``finish_time``；PENDING 单则被 51543 拒绝
"""

import pytest

from dao import db, report_dao, stock_dao

pytestmark = pytest.mark.skipif(
    not bool(db.probe().get("database") or False), reason="需要可连通的 milktea_shop 实例"
)


def test_sales_report_matches_independent_sql():
    """过程算出来的区间汇总，必须等于测试里另写一套聚合的结果。"""
    start, end = "2026-09-17", "2026-09-23"

    with db.open_session() as s:
        row = report_dao.sales_report(s, start, end)
        # 过程返回一行六列：开始 / 结束 / 订单数 / 销售数量 / 销售金额 / 会员单数 / 客单价
        _, _, proc_orders, proc_cups, proc_amount = row[0][:5]

        # 另一套写法：直接从基表聚，刻意不复用过程的任何片段
        ind = s.query_one(
            """
            SELECT COUNT(*),
                   ISNULL(SUM(d.cup), 0),
                   ISNULL(SUM(h.amount_paid), 0)
            FROM tbl_order_header AS h
            LEFT JOIN (
                SELECT order_id, SUM(qty) AS cup
                FROM tbl_order_detail GROUP BY order_id
            ) AS d ON d.order_id = h.order_id
            WHERE h.business_date BETWEEN ? AND ?
              AND h.pay_status = 'SUCCESS'
              AND h.order_status <> 'CANCELLED'
            """,
            (start, end),
        )

    assert proc_orders == ind[0], "订单数与独立聚合不一致"
    assert proc_cups == ind[1], "杯数与独立聚合不一致"
    assert abs(float(proc_amount) - float(ind[2])) < 0.005, "销售金额与独立聚合不一致"


def test_apply_movement_writes_ledger_and_keeps_a6():
    """库存统一入口：改结存 + 写流水必须同时发生，A6 恒等；不提交则自动回滚。"""
    ing = 1
    with db.open_session() as s:
        before_qty = float(s.query_one(
            "SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = ?", (ing,))[0])
        before_sum = float(s.query_one(
            "SELECT ISNULL(SUM(qty), 0) FROM tbl_stock_ledger WHERE ingredient_id = ?", (ing,))[0])

        stock_dao.apply_movement(
            s, ing, 2.5, "PURCHASE_IN", "MANUAL",
            remark="test_db_live：直连库用例（不提交，退出即回滚）",
        )

        after_qty = float(s.query_one(
            "SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = ?", (ing,))[0])
        after_sum = float(s.query_one(
            "SELECT ISNULL(SUM(qty), 0) FROM tbl_stock_ledger WHERE ingredient_id = ?", (ing,))[0])

        assert abs(after_qty - (before_qty + 2.5)) < 0.005, "结存没有按 delta 变化"
        assert abs(after_sum - (before_sum + 2.5)) < 0.005, "流水没有同步写入"
        assert abs(after_qty - after_sum) < 0.005, "A6 被破坏：结存 ≠ Σ流水"

    # 没提交 → 上下文退出时回滚，库回到原状
    with db.open_session() as s:
        restored = float(s.query_one(
            "SELECT qty_on_hand FROM tbl_ingredient WHERE ingredient_id = ?", (ing,))[0])
    assert abs(restored - before_qty) < 0.005, "回滚后结存没有复原"


def _spec_ids(s):
    cup = s.query_one("SELECT TOP 1 spec_option_id FROM tbl_spec_option WHERE spec_type='CUP' ORDER BY 1")[0]
    sugar = s.query_one("SELECT TOP 1 spec_option_id FROM tbl_spec_option WHERE spec_type='SUGAR' ORDER BY 1")[0]
    ice = s.query_one("SELECT TOP 1 spec_option_id FROM tbl_spec_option WHERE spec_type='ICE' ORDER BY 1")[0]
    return cup, sugar, ice


def _make_order(s, status, order_no):
    """造一张最小可完成订单：一条明细 + 一条扣料流水，金额自洽。"""
    cup, sugar, ice = _spec_ids(s)
    s.execute(
        """
        INSERT INTO tbl_order_header
            (order_no, business_date, pickup_no, member_id, discount_amount, amount_due,
             amount_paid, pay_method, pay_status, order_status, order_time, cashier_id)
        VALUES (?, CAST(SYSDATETIME() AS DATE), 900, NULL, 0.00, 4.00,
                4.00, 'WECHAT', 'SUCCESS', ?, SYSDATETIME(), 2)
        """,
        (order_no, status),
    )
    oid = s.query_one(
        "SELECT order_id FROM tbl_order_header WHERE order_no = ?", (order_no,))[0]
    s.execute(
        """
        INSERT INTO tbl_order_detail
            (order_id, line_no, product_id, qty, unit_price,
             cup_spec_id, sugar_spec_id, ice_spec_id, subtotal)
        VALUES (?, 1, 1, 1, 4.00, ?, ?, ?, 4.00)
        """,
        (oid, cup, sugar, ice),
    )
    s.execute(
        """
        INSERT INTO tbl_stock_ledger
            (ingredient_id, ledger_type, qty, ref_type, order_id, operator_id, ledger_time, remark)
        VALUES (54, 'SALES_USE', -0.500, 'ORDER', ?, 2, SYSDATETIME(), N'test_db_live')
        """,
        (oid,),
    )
    return oid


def test_complete_order_procedure_end_to_end():
    """过程主路径真的完成订单；非 READY 的单被 51543 拒绝。"""
    with db.open_session() as s:
        oid = _make_order(s, "READY", "LIVE-TEST-READY")
        s.execute("EXEC dbo.usp_complete_order @order_id = ?", (oid,))
        row = s.query_one(
            "SELECT order_status, finish_time FROM tbl_order_header WHERE order_id = ?", (oid,))
        assert row[0] == "COMPLETED", "过程没有把订单推到 COMPLETED"
        assert row[1] is not None, "finish_time 没有被补全"

    # 负例：PENDING 单不能完成（51543）。单独开连接，避免事务被 51543 带崩。
    with pytest.raises(Exception) as ei:
        with db.open_session() as s:
            oid = _make_order(s, "PENDING", "LIVE-TEST-PENDING")
            s.execute("EXEC dbo.usp_complete_order @order_id = ?", (oid,))
    assert "51543" in str(ei.value), f"期望 51543，实际报错：{ei.value}"
