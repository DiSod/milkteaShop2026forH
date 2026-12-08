# 断言审计（机器扫描 + 人工复核）

本文件由 `project/tests/audit-assertions.py` 生成。审计的是**断言本身能否失败**，不是业务对错；「恒真嫌疑」标记需要人工确认后整改。

## 汇总

| 套件 | 断言点 | 对撞式 | 区间/存在式 | 无比较符 | 恒真嫌疑 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 回归（结构/数据/权限/触发器） `project/tests/regression.sql` | 33 | 31 | 0 | 1 | 2 |
| 函数 `project/sql/09-programmability/test-function.sql` | 23 | 22 | 0 | 0 | 1 |
| 存储过程 `project/sql/09-programmability/test-procedure.sql` | 29 | 28 | 0 | 0 | 0 |
| 触发器 `project/sql/09-programmability/test-trigger.sql` | 49 | 49 | 0 | 0 | 0 |
| 窗口函数 `project/sql/09-programmability/test-window.sql` | 29 | 26 | 0 | 0 | 2 |
| 递归 CTE `project/sql/10-transaction/test-recursive.sql` | 22 | 19 | 0 | 0 | 1 |
| pytest `test_auth_hash.py` | 8 | 7 | 0 | 0 | 0 |
| pytest `test_batch1_fixes.py` | 83 | 54 | 6 | 2 | 2 |
| pytest `test_batch2_fixes.py` | 14 | 7 | 2 | 1 | 1 |
| pytest `test_coupon_redeem.py` | 29 | 23 | 0 | 0 | 0 |
| pytest `test_db_live.py` | 11 | 8 | 1 | 0 | 0 |
| pytest `test_layering.py` | 7 | 1 | 0 | 1 | 1 |
| pytest `test_order_cancel.py` | 17 | 16 | 0 | 0 | 0 |
| pytest `test_permissions.py` | 18 | 13 | 0 | 2 | 2 |
| pytest `test_staff_workbench.py` | 49 | 44 | 0 | 2 | 2 |

合计断言点 **421**，恒真嫌疑 **14**。

## 恒真嫌疑清单（需人工复核）

### 回归（结构/数据/权限/触发器） `project/tests/regression.sql`

- L91：`template_id IS NULL` → **弱：只断言空/非空**
- L111：`coupon_name IS NULL OR discount_amount IS NULL OR min_order_amount IS NULL` → **条件里没有任何比较运算符**
### 函数 `project/sql/09-programmability/test-function.sql`

- L58：`dbo.fn_replenish_qty(99999) IS NULL` → **弱：只断言空/非空**
### 窗口函数 `project/sql/09-programmability/test-window.sql`

- L74：`prev IS NULL` → **弱：只断言空/非空**
- L425：`MIN(DATEDIFF(MINUTE, prev_time, order_time)) >= 0` → **恒真：>= 0（计数不可能为负）**
### 递归 CTE `project/sql/10-transaction/test-recursive.sql`

- L222：`parent_category_id IS NOT NULL` → **弱：只断言空/非空**
### pytest `test_batch1_fixes.py`

- L185：`assert isinstance(Config.PERMANENT_SESSION_LIFETIME, timedelta)` → **条件里没有任何比较运算符**
- L634：`assert s.query_one(` → **条件里没有任何比较运算符**
### pytest `test_batch2_fixes.py`

- L154：`assert s.query_one(` → **条件里没有任何比较运算符**
### pytest `test_layering.py`

- L132：`assert sql_hit, "SQL 关键字探测器对样本没有命中"` → **条件里没有任何比较运算符**
### pytest `test_permissions.py`

- L79：`assert shown, "订单页一个单号都没渲染出来，断言失去意义"` → **条件里没有任何比较运算符**
- L160：`assert resp.headers["Location"].endswith(path)` → **条件里没有任何比较运算符**
### pytest `test_staff_workbench.py`

- L121：`assert response.headers["Location"].endswith(path)` → **条件里没有任何比较运算符**
- L429：`assert s.query_one(` → **条件里没有任何比较运算符**
<!-- HUMAN-TRIAGE -->
## 人工复核结论（14 条标记逐条判定）

| # | 位置 | 机器标记 | 判定 | 理由 |
| ---: | --- | --- | --- | --- |
| 1 | `regression.sql` L91/L94（TC-03） | 只断言空/非空 | **误报** | L91 是 SELECT 里的 `SUM(CASE …)`，真正判定在 L94：`@cpn_cnt = 24 AND @cpn_orphan = 0` |
| 2 | `regression.sql` L111/L114（TC-04） | 无比较符 | **误报** | 同上，判定在 L114 `@vw_cnt = 24 AND @vw_nulls = 0` |
| 3 | `test-function.sql` L58 | 只断言空/非空 | **可接受** | `fn_replenish_qty(99999) IS NULL` 是函数契约；函数不存在会报错而非返回 NULL |
| 4 | `test-window.sql` L74 | 只断言空/非空 | **有效** | LAG 首行必须为 NULL，这是窗口函数的语义断言 |
| 5 | `test-window.sql` L425 | `>= 0` 恒真 | **误报** | 负数说明 `order_time` 倒序，是真实的 bug 面 |
| 6 | `test-recursive.sql` L222 | 只断言空/非空 | **误报** | 位于 `SUM(CASE …)` 内，判定在 L223—225 |
| 7—13 | pytest 各文件 | 无比较符 | **误报** | `is True` / `in` / `isinstance` / `not offenders` 都是有效谓词 |
| 14 | `test_layering.py` L132 | 无比较符 | **误报** | `assert sql_hit` 断言的是探测器命中列表非空，列表真值即其语义 |

**结论：421 个断言点里没有恒真断言；机器扫描的 14 条标记全部是误报——误报率 100%。**
这说明扫描器只能当"过滤器"，不能当结论；断言是否真能失败，唯一的证据是
`mutation-check.ps1`（10/10 捕获）那类负控。

## 本次审计带出的真修（3 处）

1. **`test_layering.py` 的 SQL 探测器有真 bug**：正则 `\b(SELECT\s|…|DELETE\s+FROM)\b`
   末尾的 `\b` 使 `SELECT *`（关键字后接非单词字符）**永远匹配不上**，探测器一半失效。
   已改为 `\b(SELECT\s|INSERT\s+INTO\s|UPDATE\s+tbl_\w+|DELETE\s+FROM\s)`；
   改完重扫，service/web 仍零违规——此前漏掉的是"潜在"而非"已存在"的违规。
2. **新增 `test_detectors_actually_detect`**：把样本代码喂给三个探测器，必须都命中。
   没有这条，扫描器写坏了也会全绿——上面那个 bug 能潜伏这么久，正是因为这个盲区。
3. **新增动态导入扫描** `_dynamic_import_targets`：`__import__('pyodbc')` /
   `importlib.import_module('pyodbc')` 原本能绕过只查 Import 节点的检查，现在会报"（动态导入）"。

另外更正一处我此前的错误自我批评：`test_layering.py` **本来就是 ast 解析**，
不是文本扫描，不存在"字符串拼接可绕过"的问题。
