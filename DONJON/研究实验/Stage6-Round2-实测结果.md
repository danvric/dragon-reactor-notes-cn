# Stage 6 / Round 2：360 天动态闭环实测结果

日期：2026-12-05  
平台：DONJON 5.0.12  
模型：固定 LZC；每步 0.8 DAY → 四通道 REFUEL → 1.2 DAY  
运行器：[`stage6_criticality_closed_loop.py`](./stage6_criticality_closed_loop.py)

## 实验结果

- 完成 180/180 步，推进 360 模拟日。
- 1080 条候选评价，全部为 fresh DONJON true calculations。
- v16 基线：PPF 可行 180/180；联合可行（PPF≤1.3999 且 Keff≤1）19/180；mean Keff=1.0027729；max PPF=1.3992；首次 Keff>1 为 step 20。
- Round 2 选中轨迹：PPF 可行 180/180；PPF 超限 0；联合可行 25/180；严格次临界 25；超临界复核 155。
- mean Keff=1.0017819；mean PPF=1.3509；max Keff=1.0035270；max PPF=1.3983。
- 首次 Keff>1 为 step 19；首次 PPF>1.3999：无；最长连续联合可行段 18 步。
- 动态 within-step 代理 Spearman：Keff=0.8268；PPF=0.1725。

## 结论

Round 2 在全 360 天轨迹上维持了 PPF 研究判据，但联合可行仅 25/180，且很早进入超临界复核状态，说明单步贪心排序尚未解决后期状态下的联合约束问题。PPF 代理排序能力很弱，不能作为硬约束过滤器。

Round 2 提供了第三轮的同周期基线。该轮是单条贪心闭环轨迹，并非完整搜索空间或全局最优证明。

## 证据边界

本报告据 Round 2 正式终端汇总与项目记录整理。当前研究分支归档了运行器与结果摘要；未取得 Round 2 完整原始 JSON，因此此处不声称已重新逐条复核其全部 1080 个候选记录。研究阈值 PPF≤1.3999 不是机组安全许可值，固定 LZC 也不代表动态控制模型。
