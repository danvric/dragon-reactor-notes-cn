# Stage 7 / Round 3：最终长周期实验运行说明（审计修订版 v2）

日期：2026-12-05  
DONJON：5.0.12  
实验分支：`research/criticality-round3-2026-12-05`

## 0. 先纠正时间口径

每个 TINST 步骤的时间顺序是：

`0.8 DAY -> REFUEL 4 channels -> 1.2 DAY`

因此每个搜索步骤推进 **2.0 个模拟日**，并发生一次四通道换料；180 步对应 **360 个模拟日**。如果只模拟 180 个模拟日，应运行 90 步；但本项目此前锁定的长周期目标和 v16 对照基线是 180 步 / 360 天。本轮保持这一口径，不另做 180 天版本。

这里的“换料频率”是每个 2 天循环发生一次换料事件；0.8 天是本步换料前的燃耗推进，1.2 天是换料后的燃耗推进。终端 ledger 的 day=2,4,...,360 表示每个 2 天步骤结束后的累计模拟日。

## 1. 本轮回答的问题

Round 2 在 180 步 / 360 天、每步 6 个候选的设置下，完成 1080 条真实 DONJON 候选计算，但选中轨迹只有 25/180 步同时满足 `PPF<=1.3999` 与 `Keff<=1`。Round 3 检验一套扩展候选搜索策略，能否在相同物理模型和共同父状态下找到更多联合可行动作，并改善 360 天轨迹。

本轮是当前研究计划中的**最后一次完整 360 天 DONJON 搜索**。完成后进行科学收尾：核验运行完整性、状态传递、约束结果、成对候选对照、与 v16/Round 2 比较，并归档研究报告。不会预先承诺优化目标一定达成；若结果仍不满足全周期联合约束，将如实结论为“当前方法未找到全周期可行轨迹”，不为追求成功结论无限增加长周期运行。

## 2. 固定的物理条件和研究判据

- 初始状态：`SetBurnup_orig.c2m`，SHA256 必须为 `5def67be80e094c4504e75cb7429dfbd317b954bbc6e9c1565d3d41ab3d7df52`。
- v16 候选代理源：Git blob SHA1 `c3f6f30c271e4186006a34ebfbc860e60bd7674c`。
- v16 180 步历史 CSV：Git blob SHA1 `efbd5d29d787a302ced70a7b68ebe04556b6472b`。
- DONJON：5.0.12；LZC 固定，不添加未经验证的动态 LZC 控制。
- 每步：`0.8 DAY -> 4-channel REFUEL -> 1.2 DAY`，共 2 天。
- 动作：四个互异通道；各通道方向按当前状态派生为 `+8/-8`。
- 每步 12 个候选均从同一个父完整 FMAP 检查点独立分支；DONJON 是 Keff/PPF 与下一步 FMAP 状态的唯一裁判。
- PPF 研究筛选条件：`PPF<=1.3999`。`1.4000` 作为四位小数输出的边界不确定点，不计为确认可行。
- 联合可行条件：`Keff<=1.0000000` 且 `PPF<=1.3999`。严格 `Keff<1` 与恰好 `Keff=1` 在分类统计中分开。
- 可行候选中，从次临界侧尽量最大化 Keff；若某步没有联合可行候选，继续按既定降级排序选取并标注审查状态，不伪造可行解。

这两个筛选数值是本研究的阶段性研究判据，不是核电机组安全许可值或运行限值。

## 3. 成对候选设计：如何解读

每步总预算 12 个 DONJON 候选：

1. **Core 6（控制组）**：复现 Stage 6 的 top-30 候选生成规则，热度和门槛为 top-4 热度和的 72%。
2. **Wide 6（扩展组）**：当前热度排名前 60 个通道；每个动作至少包含一个排名 31–60 的通道；热度和门槛放宽为 top-4 热度和的 60%。包含代理 Keff 高分、低分、两个排名区间代表候选与随机候选。

**重要的归因边界：** Wide 组同时改变了候选通道范围（top-30 → top-60）和热度和门槛（72% → 60%），所以这是一个“扩展候选域策略包”的成对比较，不是单独隔离 top-60 的纯消融实验。如果 Wide 组更好，结论应是这套扩展策略包在当前设置下改善了候选搜索；不能仅把效果归因于通道数从 30 增至 60。

每步 Core 6 与 Wide 6 在完全相同的当前父 FMAP 状态下各自独立真算。步骤赢家从全部 12 个结果中按 Stage 6 的同一 `criticality_rank` 规则选出，赢家完整 FMAP 成为下一步父状态。因此这是一条由两组候选共同竞争形成的混合轨迹，**不是两条各自独立的 Core-only 与 Wide-only 360 天策略轨迹**。PAIR_LEDGER 会逐步输出同父状态下两组的候选可行数和最佳候选指标。

代理模型只负责提出候选；PPF 预测不作硬约束，真实 PPF 与 Keff 只取 DONJON 输出。

## 4. 预算、续跑和文件保护

- 完整轨迹：180 步。
- 已提交候选结果：最多 180×12 = **2160 条**。
- 若全程不中断且没有失败重试，DONJON 调用次数为 2160。若某候选因 DONJON 非零退出、解析失败或中断而未提交，恢复时只重跑该未提交候选；因此 `DONJON invocation attempts` 可能高于 2160，而已提交候选会复用，不会整步重算。
- 每个候选的真实结果、完整 FMAP 检查点和 4560 项 BURN-INST 向量会先写入当前步骤的 candidate journal；只有三个文件和校验值完整时，才视为已提交候选。
- 整步 12 个候选完成后，选择赢家、原子提交步骤进度与胜出 FMAP，再清理该步骤的临时候选缓存。
- 如果中断，完全相同命令续跑；已提交候选将显示 `CACHED-COMMITTED`，未提交候选重新调用 DONJON。
- 不要并行运行 Stage 6/Stage 7，也不要同时运行两个 Stage 7 进程。
- 不要使用 `kill -9` 或强制关闭 WSL；可能跳过 Python `finally`。若系统级强制终止，先检查四个受保护文件和临时 FMAP 文件，不要直接重跑。

## 5. 文件放置与文件指纹

将以下文件放在 DONJON 根目录：

- `stage6_criticality_closed_loop.py`
- `stage7_expanded_pool_search.py`
- `test_stage7_mock.py`（仅软件回归测试，不调用 DONJON）

运行器会验证 Stage 6 依赖文件 SHA256。运行前核对：

- Stage 6：`615998f651f5143cd493e278ab7cf8dd07c93a61c793ac7339dc207be9027edd`
- Stage 7：`ff1567153cbcea10cac15ec549f061520cc1b19ac9193b95b61c32fb02dec161`
- Mock test：`4552f3543166ff3d8ab15694875a6c731f1fd74c3c55661e87f614230ad12fd7`

Stage 7 使用独立状态目录和输出，不覆盖 Stage 6：

- `stage7_round3_final_state/`
- `stage7_round3_final_state/stage7_round3_final_results.json`
- 根目录副本：`stage7_round3_final_results.json`
- 终端日志：`stage7_round3_final_terminal.log`

## 6. 运行命令

在 WSL 终端执行：

```bash
cd /mnt/e/Programming/Ubuntu22/Version5.0/Donjon

sha256sum stage6_criticality_closed_loop.py stage7_expanded_pool_search.py test_stage7_mock.py

python3 -m py_compile stage6_criticality_closed_loop.py stage7_expanded_pool_search.py test_stage7_mock.py

python3 -u stage7_expanded_pool_search.py --self-test-only

python3 test_stage7_mock.py

python3 -u stage7_expanded_pool_search.py --dry-run --steps 180 --budget 12 --seed 20261205

set -o pipefail
python3 -u stage7_expanded_pool_search.py --steps 180 --budget 12 --seed 20261205 2>&1 | tee -a stage7_round3_final_terminal.log
```

正式运行前，自检、mock 回归和 dry-run 均须通过。`--self-test-only` 和 `--dry-run` 不调用真实 DONJON；最后一条才是正式计算。

## 7. 第三轮验收与第三轮后的科学收尾

运行完成必须出现：

- `ROUND 3 FINAL SUMMARY`
- `PAIR_LEDGER_BEGIN` 至 `PAIR_LEDGER_END`（180 行，逐步 Core/Wide 成对统计）
- `STEP_LEDGER_BEGIN` 至 `STEP_LEDGER_END`（180 行选中轨迹）
- `RESTORE PASS`

关键核验：180/180 步；提交候选 2160 条；每步 Core/Wide 各 6 条；候选返回码均为 0；逐步 Keff/PPF 均有限；父状态 FMAP hash 连续；无缺失步骤；最终受保护文件恢复通过。

第三轮后不再安排新的完整 360 天 DONJON 运行。科学收尾包括：

1. 审核上述完整性、FMAP 状态链、候选日志与文件恢复。
2. 计算 Core/Wide 的同父状态差异、联合可行候选总数、Wide-only recovery、最佳候选表现和最终选择轨迹。
3. 与 v16 历史基线、Stage 6 Round 2 结果对照；分开报告 PPF 可行、Keff<=1、严格次临界和联合可行，不将这些指标混用。
4. 归档实验脚本、SHA、实际结果、限制和最终结论到研究分支；形成阶段性科研报告。

若运行器或 DONJON 计算无效（hash 错误、缺步、状态链损坏、指标解析失败、恢复失败），必须先修复并重跑受影响的实验部分，不能把无效运行当作科学收尾。若实验有效但全周期仍不满足联合约束，仍然可以完成研究收尾，结论应是“在当前固定 LZC、候选动作定义、候选预算与搜索策略下，未找到 360 天全周期联合可行轨迹”，而不是继续无期限增加实验轮数。

本项目范围不包括多随机种子统计显著性、动态 LZC 控制、真实机组安全验证或安全许可结论。若未来要作这些主张，需要独立研究，不能把它们暗含在本次 360 天结果里。

## 8. 第四轮对话只需提供的终端内容

不需要上传 JSON。复制以下全部内容即可：

1. `ROUND 3 FINAL SUMMARY`
2. `PAIR_LEDGER_BEGIN` 至 `PAIR_LEDGER_END`
3. `STEP_LEDGER_BEGIN` 至 `STEP_LEDGER_END`
4. `RESTORE PASS`

如果中途失败，则先发错误末尾和最后一个完整 `CHECKPOINT`；已提交候选会在续跑时自动读取，无需再次上传文件。