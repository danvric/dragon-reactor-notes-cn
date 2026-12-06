# Stage 7 / Round 3：第三轮实测结果与数据审计

日期：2026-12-06  
平台：DONJON 5.0.12  
实验分支：`research/criticality-round3-2026-12-05`  
完整原始终端记录：[`Stage7-Round3-完整终端记录.txt`](./Stage7-Round3-完整终端记录.txt)  
运行器、测试与协议：见本目录的 `stage7_expanded_pool_search.py`、`stage6_criticality_closed_loop.py`、`test_stage7_mock.py`、`round3_execution_protocol.md)。

## 1. 完成状态与物理口径

每步执行 `0.8 DAY → REFUEL 4 channels → 1.2 DAY`，推进 2.0 模拟日；180 步等于 360 模拟日。180 模拟日只对应 90 步，本轮没有另跑 180 天版本。

- Completed：180/180 steps。
- 已提交候选评价：2160（每步 Core 6 + Wide 6）。
- DONJON invocation attempts：2162。调用尝试数与已提交候选数是不同计数；额外 2 次尝试与运行器的未提交候选重试机制相容，但所附终端摘要未逐项列出这两次尝试的过程。
- 终端记录包含 180 行 PAIR_LEDGER、180 行 STEP_LEDGER 与 `RESTORE PASS`；`SetBurnup.c2m`、两个 `Candu6.x2m` 与原始 `Candu6.result` 均按运行器输出恢复。
- 研究判据：PPF≤1.3999 且 Keff≤1.0；PPF=1.4000 不计为确认可行。该判据不是机组安全限值。

## 2. 选中轨迹的独立重算

| 指标 | Round 3 |
|---|---:|
| PPF 可行 | 178/180 |
| PPF 超限 | 2/180（step 104、105） |
| 联合可行 | 89/180 |
| 严格次临界 | 88 |
| 恰好 Keff=1.0000000 | 1（step 26） |
| 可行但超临界、需复核 | 89 |
| mean Keff | 1.0002510 |
| mean PPF | 1.3483 |
| max Keff | 1.0020140 |
| max PPF | 1.4048 |
| 首次 Keff>1 | step 85 |
| 首次 PPF>1.3999 | step 104 |
| 最长连续联合可行段 | 84 步（168 模拟日） |

以上指标由 180 行 STEP_LEDGER 重新计算，和终端摘要吻合。

## 3. 与历史基线及 Round 2 比较

| 指标 | v16 基线 | Round 2 | Round 3 |
|---|---:|---:|---:|
| 联合可行步数 | 19/180 | 25/180 | 89/180 |
| PPF 可行步数 | 180/180 | 180/180 | 178/180 |
| mean Keff | 1.0027729 | 1.0017819 | 1.0002510 |
| max PPF | 1.3992 | 1.3983 | 1.4048 |
| 首次 Keff>1 | 20 | 19 | 85 |
| 最长联合可行段 | — | 18 | 84 |

Round 3 的联合可行步数相较 v16 增加 70 步、相较 Round 2 增加 64 步；mean Keff 分别降低约 252 pcm、153 pcm。与此同时，Round 3 丢失了 PPF 全周期可行性，出现两步超限。因此它改善了临界性联合可行表现，但并未在所有指标上支配旧轨迹，更没有达到 180/180 全周期联合可行目标。

## 4. Core / Wide 同父状态成对比较

每步 Core 6 和 Wide 6 都从同一个父 FMAP 状态独立评价；赢家从 12 个候选中选出并成为下一步父状态。因此这是一条 Core/Wide 共同竞争形成的混合轨迹，不是两条独立的 Core-only 与 Wide-only 360 天轨迹。

| 指标 | Core 6 | Wide 6 |
|---|---:|---:|
| 候选评价数 | 1080 | 1080 |
| 联合可行候选数 | 110 | 300 |
| 至少含一个联合可行候选的步骤 | 40 | 89 |

- Wide-only recovery：49 步，即 Wide 存在联合可行候选、Core 当步没有。
- 最终选中 Wide：148 步。
- 每步 12 候选中，STEP_LEDGER 的 `joint_candidates` 合计 410；与 PAIR_LEDGER 中 Core 110 + Wide 300 = 410 完全一致。
- Wide 同时改变通道候选池范围（top-30 扩至 top-60）与热度和门槛（0.72 放宽至 0.60），因此只能归因于“扩展候选策略包”，不能把收益单独归因于 top-60 一个因素。

## 5. 代理表现与来源标签统计口径

- 动态 within-step proxy Spearman：Keff=0.8797、PPF=0.2641（180 个逐步比较）。Keff 代理可用于候选排序研究；PPF 代理不足以承担约束判断。所有 PPF 可行性最终由 DONJON 真算决定。
- Candidate source summary 的各来源 `n` 与 PPFbad 是按候选的 `proposals` 标签逐项聚合，来源标签不是互斥分组；同一候选可对多个标签作贡献。因此各来源桶的总和可以超过 2160，不能将来源桶直接相加当成唯一候选计数，也不能单凭这些汇总做来源排名。唯一候选总数以 2160 条已提交记录及 Core/Wide 主账本为准。

## 6. 数据完整性审计与证据限制

本次可独立复核的材料是完整终端文本、180 行 PAIR_LEDGER、180 行 STEP_LEDGER 与恢复结果。复算检查通过：
1. PAIR_LEDGER、STEP_LEDGER 均完整 180 行，Day 从 2 到 360；
2. Core 与 Wide 候选数各 1080，总计 2160；
3. Core/Wide 联合可行候选总数 110+300=410，与 STEP_LEDGER 的逐步联合可行候选数总和吻合；
4. 主轨迹 PPF、Keff、首个超限步、最长连续联合可行段均与 FINAL SUMMARY 一致；
5. 终端输出 `RESTORE PASS`。

证据限制：当前归档的第三轮原始件是终端汇总与完整双账本；未取得本轮完整结果 JSON / 每候选缓存 journal，所以本次没有独立逐条重验 2160 条候选的 return code、FMAP checkpoint SHA 与全部 burn vectors。报告不将此处的账本审计夸大为逐个检查点哈希审计。

## 7. 最终判断

第三轮有效回答了扩展候选搜索策略是否能提高当前模型下的联合可行候选覆盖率：答案是明显提高（同父状态比较下 Wide 300 个联合可行候选、89 步至少找到一个；Core 为 110 个、40 步；Wide-only recovery 49 步）。但选中混合轨迹只达到 89/180 联合可行，且有两步 PPF 超限。

**当前目标没有完成，但第三轮数据足以作为本研究固定 LZC、既定候选预算和策略包下的阶段性终点。无需为了追求 180/180 成功而再跑一轮完整 360 天 DONJON。** 下一步是科学结项与归档，不是第四轮长周期搜索。
