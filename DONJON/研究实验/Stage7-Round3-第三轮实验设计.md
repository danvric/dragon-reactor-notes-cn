# Stage 7 / Round 3：最终 360 天成对扩域实验

日期：2026-12-05  
DONJON：5.0.12  
初态 SHA256：5def67be80e094c4504e75cb7429dfbd317b954bbc6e9c1565d3d41ab3d7df52

## 时间口径

每个步骤执行 `0.8 DAY → REFUEL 4 channels → 1.2 DAY`，推进 2.0 个模拟日。180 步因此是 360 天；180 个模拟日仅为 90 步。v16 基线有 180 行，Day 字段从 2 到 360。本轮保持 180 步，以便和现有基线严格对照。

## Round 2 验收

- 180/180 步，360 天；1080 次真实 DONJON 候选计算。
- 选中轨迹 PPF 合格 180/180，最大 PPF=1.3983。
- 联合可行（PPF<=1.3999 且 Keff<=1）仅 25/180；首次 Keff>1 为第 19 步；最长连续联合可行 18 步。
- 平均 Keff=1.0017819，相比 v16 基线 1.0027729 改善约 99 pcm。
- 结论：长周期轨迹已完整推进，但全周期次临界约束目标未达成。

## Round 3 研究问题和成对设计

检验扩展候选搜索策略能否在相同父 FMAP 状态下找到更多联合可行动作，并改善 360 天轨迹。固定初态、DONJON deck、LZC、每步物理时序、四通道动作定义与临界性排序规则。

每步总预算 12：
1. **Core 6**：复现 Stage 6 top-30、heat sum >= top-4 heat sum 的 0.72 候选规则。
2. **Wide 6**：候选通道来自 top-60，至少一个通道排名 31–60；heat sum >= top-4 heat sum 的 0.60。

Wide 同时改变通道池范围和热度门槛，因此是“扩展候选域策略包”，不是单独隔离 top-60 的纯消融。每步 12 个候选都从同一个父 FMAP 独立分支，赢家成为下一步父状态。因此最终轨迹是 Core/Wide 联合竞争形成的混合轨迹，不是 Core-only 与 Wide-only 两条独立策略轨迹。

PPF 预测不作硬约束；DONJON 真算 Keff/PPF 决定选优。研究判据 PPF<=1.3999、Keff<=1 不是机组安全许可值。

## 执行与恢复

最多提交 180 x 12 = 2160 条候选结果。每个候选的结果、FMAP checkpoint、4560 项 BURN-INST 向量逐项保存并做 SHA 校验；当前步骤已提交候选在中断后会复用，未提交候选才重新调用 DONJON。若全程无失败重试，则 DONJON 调用 2160 次；失败候选重试时 invocation attempts 可超过 2160。程序会分别报告 committed candidate evaluations 和 DONJON invocation attempts。

第三轮是当前固定 LZC、180 步/360 天动态换料研究计划中的最后一次完整长周期搜索。运行有效后执行数据审计和报告收尾，不预先安排第四次完整 360 天运行。如果最终仍未达到 180/180 联合可行，则如实结论为当前模型和搜索策略没有找到全周期联合可行轨迹，不把失败写成成功。

## 文件指纹

- Stage 6 dependency SHA256: 615998f651f5143cd493e278ab7cf8dd07c93a61c793ac7339dc207be9027edd
- Stage 7 runner SHA256: ff1567153cbcea10cac15ec549f061520cc1b19ac9193b95b61c32fb02dec161
- Mock test SHA256: 4552f3543166ff3d8ab15694875a6c731f1fd74c3c55661e87f614230ad12fd7

## 运行命令

从 DONJON 根目录运行：

    python3 -m py_compile stage6_criticality_closed_loop.py stage7_expanded_pool_search.py test_stage7_mock.py
    python3 -u stage7_expanded_pool_search.py --self-test-only
    python3 test_stage7_mock.py
    python3 -u stage7_expanded_pool_search.py --dry-run --steps 180 --budget 12 --seed 20261205
    set -o pipefail
    python3 -u stage7_expanded_pool_search.py --steps 180 --budget 12 --seed 20261205 2>&1 | tee -a stage7_round3_final_terminal.log

结果保存在 `stage7_round3_final_state/` 和根目录 `stage7_round3_final_results.json`。终端会输出 ROUND 3 FINAL SUMMARY、PAIR_LEDGER 与 STEP_LEDGER；第三轮对话只需回传这些区块及 RESTORE PASS，不需要上传 JSON。

本轮范围不包括多随机种子统计显著性、动态 LZC 控制或真实机组安全验证；这些不能从本轮结果中推断。
