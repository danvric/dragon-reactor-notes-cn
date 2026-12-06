# DONJON 研究实验区

本目录归档 CANDU-6 连续换料优化研究从历史算法探索、初态单步比较、完整 FMAP 状态恢复，到 180 步 / 360 模拟日临界性约束搜索的设计、运行器、结果与结项边界。

## 分支与版本纪律

- 当前综合研究分支：`research/criticality-round3-2026-12-05`。
- `main` 保持不变；本次研究结果不自动合并到 main。
- 旧 v16/v17、早期 GA/PSO/BP 与历史 CSV 保留原样，不用新结论覆盖旧实验。
- DONJON 5.0.12 真算是 Keff、PPF 与动态 FMAP 状态的最终评价来源；代理只负责候选排序。
- PPF≤1.3999 是本研究阶段性筛选阈值，不是机组安全许可值。

## 阶段状态

| 阶段 | 研究内容 | 状态与结论 |
|---|---|---|
| Stage 1 | 初态单步算法探索 | 64 个唯一候选；未证明 PSO 或 Ridge 普遍胜出 |
| Stage 2 | 同候选域 Ridge 排序消融 | 142 条唯一 DONJON 真算；PPF 代理不能作硬约束 |
| Stage 3 | PSO / 局部 / Pareto / 多样性扩展 | 新增 158 条，累计 300 条初态唯一物理评价；无稳健算法赢家 |
| Stage 4D–4F | 完整 FMAP 独立进程恢复与递归审计 | 真实 DONJON PASS；前 10 步 / 20 天 step3–10，72,960 个 BURN/POWER 标量逐项一致 |
| Stage 5 | GA 与 BP 初态单步实测 | GA 48/48 PPF 可行；BP 40/48；BP Keff OOF 较强，PPF 仍不能替代真算 |
| Stage 6 / Round 2 | 动态临界性约束 360 天搜索 | 180/180 步、1080 候选；联合可行 25/180，PPF 180/180 |
| Stage 7 / Round 3 | Core/Wide 同父状态成对扩域搜索 | 180/180 步、2160 已提交候选；联合可行 89/180，PPF 178/180；已进行科学结项 |

## 最终研究判断

第三轮把联合可行步数从 v16 的 19/180、Round 2 的 25/180 提高到 89/180；Wide 组在相同父 FMAP 状态下有 300 个联合可行候选、89 步至少找到一个，并带来 49 步 Wide-only recovery。与此同时第三轮出现 2 个 PPF 超限步骤，因此**180/180 全周期联合可行目标仍未达成**。

当前固定 LZC、候选动作定义、候选预算与搜索策略下的研究已达到阶段性收尾条件；不预先追加第四次完整 360 天 DONJON 搜索。动态 LZC、多随机种子统计显著性及真实机组安全验证均不在本研究已完成范围内。

## 主要报告与原始材料

- [综合成果与最终结项报告](./科研阶段成果与结项边界.md)
- [第一轮算法与数据审计](./第一轮-算法与数据审计.md)
- [Stage 1](./阶段1-初始态单步算法对比.md) · [Stage 2](./阶段2-同候选域Ridge排序消融.md) · [Stage 3](./阶段3-PSO实现审计.md) · [Stage 4](./阶段4-Keff临界性目标修订.md)
- [Stage 4E](./阶段4E-五步递归完整FMAP审计.md) · [Stage 4F](./阶段4F-十步递归完整FMAP审计.md)
- [Stage 5 GA/BP 实测结果](./Stage5-GA-BP-实测结果.md) · [Stage 5 原始 JSON](./Stage5-GA-BP-完整结果.json)
- [Stage 6 Round 2 结果](./Stage6-Round2-实测结果.md)
- [Stage 7 Round 3 结果与数据审计](./Stage7-Round3-第三轮实测结果与数据审计.md) · [完整终端双账本](./Stage7-Round3-完整终端记录.txt)
- [Stage 7 执行协议](./round3_execution_protocol.md) · [发布前审计](./round3_prerun_audit.md)

## 运行器与测试

- `stage1_related_single_step_benchmark_recovered.py`：从资料库恢复的相关单步基准代码；方向逻辑与 Stage 1 报告记载不一致，不作为该轮历史结果的复现运行器。
- `stage3_batch_experiment.py`：Stage 3 单步候选批量 DONJON runner（输入指纹与候选去重）。
- `stage4d_full_fmap_checkpoint_audit.py`、`stage4_state_timing_audit.py`、`stage4f_ten_step_fmap_chain_audit.py`：状态时序审计与完整 FMAP 恢复验证。
- `stage5_ga_bp_benchmark.py`：初态 GA/BP 实测。
- `stage6_criticality_closed_loop.py`：Round 2 360 天闭环。
- `stage7_expanded_pool_search.py`：Round 3 Core/Wide 扩域搜索。
- `test_stage6_mock.py`、`test_stage7_mock.py`：中断恢复、缓存复用与文件恢复的软件 mock 测试，不执行 DONJON 物理计算。

本目录区分“真实 DONJON 计算”“离线代码自检”“mock 软件测试”，三者不互相替代。
