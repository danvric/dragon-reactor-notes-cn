# Stage 7 / Round 3：top-60 扩域成对实验

日期：2026-12-05  
DONJON：5.0.12  
初态 SHA256：5def67be80e094c4504e75cb7429dfbd317b954bbc6e9c1565d3d41ab3d7df52  

## Round 2 验收

- 180/180 步，360 天；1080 次真实 DONJON 候选计算。
- 选中轨迹 PPF 合格 180/180，最大 PPF=1.3983。
- 联合可行（PPF<=1.3999 且 Keff<=1）仅 25/180；首次 Keff>1 为第 19 步；最长连续联合可行 18 步。
- 平均 Keff=1.0017819，相比 v16 基线 1.0027729 改善约 99 pcm。
- 结论：长周期轨迹已完整推进，但全周期次临界约束目标未达成。

## Round 3 研究问题

在相同初态、DONJON deck、固定 LZC、每步 0.8 DAY -> 4 通道 REFUEL -> 1.2 DAY、四通道动作与同一选优规则下，检验 top-30 扩展至 top-60、每步预算从 6 提高至 12，是否能找到更多联合可行动作。

每步采用成对设计：
1. Core 6：复现 Stage 6 的前六个候选生成逻辑。
2. Wide 6：来自 top-60，至少含一个排序 31–60 的通道，四通道热度和 >= top-4 热度和的 60%。
3. 所有 12 个候选都从相同父 FMAP 检查点独立分支；DONJON 是 Keff/PPF 与 FMAP 状态的唯一裁判。
4. v16 Keff 代理只用于排序；PPF 预测不作硬约束。

最大预算：180 x 12 = 2160 次新 DONJON 计算。每一步赢家继续作为下一步父 FMAP。若扩大候选域仍无法找到联合可行候选，后续再单独研究非贪心/临界性余量策略，不在本轮同时更改多个因素。

## 运行文件指纹

- stage6_criticality_closed_loop.py SHA256: 615998f651f5143cd493e278ab7cf8dd07c93a61c793ac7339dc207be9027edd
- stage7_expanded_pool_search.py SHA256: 4f6a11f92cb8e9460aa1efb6e82e0d8e944053b9c9478931ea8de11ee0f9d7804
- test_stage7_mock.py SHA256: a59d41ac06e135ed735507abfcd40e121f83ecbb5a9c98d3deb076f1d4b85b73

Stage 7 runner imports the pinned Stage 6 module and fails fast if its SHA256 differs.

## 运行命令

从 DONJON 根目录执行：

    python3 -m py_compile stage6_criticality_closed_loop.py stage7_expanded_pool_search.py
    python3 -u stage7_expanded_pool_search.py --self-test-only
    python3 -u stage7_expanded_pool_search.py --dry-run --steps 180 --budget 12 --seed 20261205
    set -o pipefail
    python3 -u stage7_expanded_pool_search.py --steps 180 --budget 12 --seed 20261205 2>&1 | tee -a stage7_round3_terminal.log

正式运行最多 2160 次 DONJON 调用。正常中断后使用同一命令续跑，不要加 --fresh。不要并行运行多个 DONJON 实验。输出位置：stage7_round3_state/ 和 stage7_round3_results.json。

## 结论边界

PPF<=1.3999 与 Keff<=1 是本研究的阶段性筛选标准，不是机组安全许可值。结果只适用于当前 DONJON 研究模型与固定 LZC 假设，不是实际机组运行建议或安全证明。
