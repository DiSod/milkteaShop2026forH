/* ============================================================
 * 脚本：q01.sql
 * 用途：Q01 参考查询 —— 查询所有在售商品（ON_SALE）的编码、名称与基础价
 * 口径：product_status = 'ON_SALE'
 * ============================================================ */
SELECT
    p.product_code,
    p.product_name,
    p.base_price
FROM tbl_product AS p
WHERE p.product_status = 'ON_SALE'
ORDER BY
    p.base_price DESC,
    p.product_code ASC;
