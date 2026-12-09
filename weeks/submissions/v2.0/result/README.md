# v2.0 · result 证据索引

生成时间：2026-12-09 10:45:30　（`capture.ps1` 自动生成，勿手改）

| # | 周次 | 证据 | 文件 | 退出码 | 摘要 |
|---|---|---|---|---|---|
| 00 | 前置 | 99-rebuild（干净基线） | [`00-99-rebuild-干净基线-.txt`](00-99-rebuild-干净基线-.txt) | 0 | 【迁移06】事务提交成功。 |
| 01 | 10 | 第10周 函数断言 test-function | [`01-第10周-函数断言-test-function.txt`](01-第10周-函数断言-test-function.txt) | 0 | 【函数测试结论】22 条用例全部通过。 |
| 02 | 10 | 第10周 过程断言 test-procedure | [`02-第10周-过程断言-test-procedure.txt`](02-第10周-过程断言-test-procedure.txt) | 0 | 【过程测试结论】38 条用例全部通过。 |
| 03 | 11 | 第11周 触发器断言 test-trigger | [`03-第11周-触发器断言-test-trigger.txt`](03-第11周-触发器断言-test-trigger.txt) | 0 | 【触发器测试总览】总用例数: 25 \| 通过数: 25 \| 失败数: 0 |
| 04 | 11 | 第11周 窗口查询 test-window | [`04-第11周-窗口查询-test-window.txt`](04-第11周-窗口查询-test-window.txt) | 0 | 【窗口函数测试结论】30 条用例全部通过。 |
| 05 | 12 | 第12周 递归查询 test-recursive | [`05-第12周-递归查询-test-recursive.txt`](05-第12周-递归查询-test-recursive.txt) | 0 | 【递归查询测试结论】15 条用例全部通过。 |
| 06 | 12 | 第12周 订单事务 order_transaction | [`06-第12周-订单事务-order_transaction.txt`](06-第12周-订单事务-order_transaction.txt) | 0 | 【完成事务结论】过程主路径成功、触发器兜底生效、清理后库复原 —— 完成语义已补齐。 |
| 07 | 12 | 第12周 补货事务 restock_transaction | [`07-第12周-补货事务-restock_transaction.txt`](07-第12周-补货事务-restock_transaction.txt) | 0 | 【TX4 结论】✅ PASS —— 中途抛错整单回滚，零半边账；清理后采购单 8 张、流水 13851 条、结存漂移 0 行。 |
| 08 | 10 | 第10周 整合对账 recon-integration | [`08-第10周-整合对账-recon-integration.txt`](08-第10周-整合对账-recon-integration.txt) | 0 | coupon_id   coupon_code          券面额          订单金额         应用_折扣        函数_折扣        结论 |
| 09 | 全库 | 全库回归 regression（22 项） | [`09-全库回归-regression-22-项-.txt`](09-全库回归-regression-22-项-.txt) | 0 | 【回归测试结论】🎉 22 项自动化断言全绿通过！模式演进、数据完整性与基线语义 100% 保持！ |
| 10 | 应用 | 应用层 pytest（65 条） | [`10-应用层-pytest-65-条-.txt`](10-应用层-pytest-65-条-.txt) | 0 | 65 passed in 6.87s |
| 11 | 13 | 第13周 环境基线 env-baseline | [`11-第13周-环境基线-env-baseline.txt`](11-第13周-环境基线-env-baseline.txt) | 0 | 结论：环境基线已记录（版本、数据库选项、当前会话隔离级别、对象计数）。 |
| 12 | 13 | 第13周 对象调用取证 object-calls | [`12-第13周-对象调用取证-object-calls.txt`](12-第13周-对象调用取证-object-calls.txt) | 0 | 结论：9 个可编程对象的正常与异常调用已逐个取证，库已回滚。 |

> 想看排版后的版本：打开 [`index.html`](index.html)（同目录，由 `build-result-html.py` 生成）。
>
> 判定口径：**以退出码为准**，不看输出里有没有 PASS 字样。
> 其余手工/脚本类证据（并发实验、死锁取证、抽样手算、变异测试、负控、干净克隆复现）见同目录各文件。
