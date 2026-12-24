"""优惠券数据访问：模板维护、批量发券、查券、核销、退回。

说明：
  · v1.0 建库时由 ``project/sql/11-migration/migration-07-coupon-redemption.sql``
    默认发放 6 张种子券；店长 CRM 与营销模块支持运行时创建/启停模板并批量发券。
  · 模板不提供物理删除（``tbl_coupon`` 通过外键引用 ``template_id``），统一通过
    ``is_active = 0`` 停用下线。
  · ``mark_used`` 用 ``WHERE status='UNUSED' AND 当前时间在有效期内`` 的
    受影响行数判成败（乐观并发）。**这条 SQL 不能带 ``SET NOCOUNT ON``**，
    否则 ``cursor.rowcount`` 恒为 -1，"券已被用掉"就检测不出来。
  · 退券：过滤唯一索引 ``uq_order_header_coupon`` 已排除 ``CANCELLED`` 状态，
    取消订单可直接保留 ``coupon_id`` 作为审计关联，仅需 ``release`` 把券退回 ``UNUSED``。
"""


def list_templates(s) -> list:
    """列出全部优惠券模板（启用优先，按模板编号升序）。"""
    return s.query(
        """
        SELECT template_id, template_code, template_name, source,
               discount_amount, min_order_amount, is_active, created_at
          FROM tbl_coupon_template
         ORDER BY is_active DESC, template_id ASC
        """
    )


def get_template(s, template_id: int):
    """按主键查单条优惠券模板。"""
    return s.query_one(
        """
        SELECT template_id, template_code, template_name, source,
               discount_amount, min_order_amount, is_active, created_at
          FROM tbl_coupon_template
         WHERE template_id = ?
        """,
        (template_id,),
    )


def find_template_by_code(s, template_code: str):
    """按模板编码查重。"""
    return s.query_one(
        """
        SELECT template_id, template_code
          FROM tbl_coupon_template
         WHERE template_code = ?
        """,
        (template_code,),
    )


def insert_template(
    s,
    template_code: str,
    template_name: str,
    source: str,
    discount_amount,
    min_order_amount,
    is_active: int = 1,
) -> int:
    """新建优惠券模板并返回自增主键。不提交。"""
    row = s.query_one(
        """
        DECLARE @out TABLE (template_id INT);
        INSERT INTO tbl_coupon_template
            (template_code, template_name, source, discount_amount, min_order_amount, is_active)
        OUTPUT INSERTED.template_id INTO @out (template_id)
        VALUES (?, ?, ?, ?, ?, ?);
        SELECT template_id FROM @out;
        """,
        (template_code, template_name, source, discount_amount, min_order_amount, is_active),
    )
    return int(row[0])


def set_template_active(s, template_id: int, is_active: int) -> int:
    """切换模板启用/停用状态（不做物理删除）。不提交。"""
    return s.execute(
        """
        UPDATE tbl_coupon_template
           SET is_active = ?
         WHERE template_id = ?
        """,
        (1 if is_active else 0, template_id),
    )


def insert_coupons_batch(s, rows: list) -> int:
    """在同一事务内批量插入优惠券实例（status='UNUSED', used_time=NULL）。不提交。

    ``rows`` 中每项为 ``(coupon_code, member_id, template_id, valid_from, valid_to)``。
    """
    if not rows:
        return 0
    sql = """
        INSERT INTO tbl_coupon
            (coupon_code, member_id, template_id, valid_from, valid_to, status, used_time)
        VALUES (?, ?, ?, ?, ?, 'UNUSED', NULL)
    """
    s.execute_many(sql, rows)
    return len(rows)


def list_member_ids_with_active_template(s, template_id: int, member_ids: list) -> set:
    """查询给定会员集合中已持有该模板有效未使用券（UNUSED 且未过期）的 member_id 集合。"""
    ids = [int(mid) for mid in member_ids]
    if not ids:
        return set()
    placeholders = ", ".join("?" for _ in ids)
    rows = s.query(
        """
        SELECT DISTINCT member_id
          FROM tbl_coupon
         WHERE template_id = ?
           AND status = 'UNUSED'
           AND valid_to > SYSDATETIME()
           AND member_id IN (""" + placeholders + """)
        """,
        (template_id, *ids),
    )
    return {int(r[0]) for r in rows}


def list_for_member(s, member_id: int) -> list:
    """会员的全部券，附模板面额/门槛与三态（AVAILABLE / USED / EXPIRED）。"""
    return s.query(
        """
        SELECT c.coupon_id, c.coupon_code, t.template_name,
               t.discount_amount, t.min_order_amount,
               c.valid_from, c.valid_to, c.status, c.used_time,
               CASE
                   WHEN c.status = 'USED' THEN 'USED'
                   WHEN SYSDATETIME() BETWEEN c.valid_from AND c.valid_to THEN 'AVAILABLE'
                   ELSE 'EXPIRED'
               END AS state
          FROM tbl_coupon c
          JOIN tbl_coupon_template t ON t.template_id = c.template_id
         WHERE c.member_id = ?
         ORDER BY CASE
                      WHEN c.status = 'USED' THEN 1
                      WHEN SYSDATETIME() BETWEEN c.valid_from AND c.valid_to THEN 0
                      ELSE 2
                  END,
                  c.valid_to, c.coupon_id
        """,
        (member_id,),
    )


def list_available(s, member_id: int) -> list:
    """下单页下拉用：只取现在真的能用的券。"""
    return s.query(
        """
        SELECT c.coupon_id, c.coupon_code, t.template_name,
               t.discount_amount, t.min_order_amount, c.valid_to
          FROM tbl_coupon c
          JOIN tbl_coupon_template t ON t.template_id = c.template_id
         WHERE c.member_id = ?
           AND c.status = 'UNUSED'
           AND SYSDATETIME() BETWEEN c.valid_from AND c.valid_to
         ORDER BY t.discount_amount DESC, c.valid_to
        """,
        (member_id,),
    )


def get_redeemable(s, coupon_id: int, member_id: int):
    """取一张**属于该会员、未使用、在有效期内**的券；返回 (面额, 门槛) 或 None。"""
    return s.query_one(
        """
        SELECT t.discount_amount, t.min_order_amount
          FROM tbl_coupon c
          JOIN tbl_coupon_template t ON t.template_id = c.template_id
         WHERE c.coupon_id = ?
           AND c.member_id = ?
           AND c.status = 'UNUSED'
           AND SYSDATETIME() BETWEEN c.valid_from AND c.valid_to
        """,
        (coupon_id, member_id),
    )


def mark_used(s, coupon_id: int, member_id: int) -> int:
    """核销：返回受影响行数（1 = 成功，0 = 已被用掉或刚好过期）。不提交。"""
    # 显式 SET NOCOUNT OFF 作为兜底，防止任意外部会话设置导致 rowcount 恒为 -1
    return s.execute(
        """
        SET NOCOUNT OFF;
        UPDATE tbl_coupon
           SET status = 'USED', used_time = SYSDATETIME()
         WHERE coupon_id = ?
           AND member_id = ?
           AND status = 'UNUSED'
           AND SYSDATETIME() BETWEEN valid_from AND valid_to
        """,
        (coupon_id, member_id),
    )


def release(s, coupon_id: int) -> int:
    """退券：USED → UNUSED，``used_time`` 一并置空（有 CHECK 约束盯着）。"""
    return s.execute(
        """
        UPDATE tbl_coupon
           SET status = 'UNUSED', used_time = NULL
         WHERE coupon_id = ? AND status = 'USED'
        """,
        (coupon_id,),
    )
