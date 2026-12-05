# 状态续算（state transfer）—— 解决“历史重算导致每步越来越慢”

## 一句话
把 DONJON 跑完一步后的 4560 个棒束燃耗写回 `SetBurnup.c2m`，下一步直接从该状态起算，
**每步恒定 6~7 秒，不随步数增长**；原方案 `evaluate_restart` 每步要重放全部历史，是 O(N)。

## 关键接口（IGE-344 手册）
- `RESINI:` 的 `INST-BVAL BUND <4560 个值>`：直接注入每个棒束的瞬时燃耗。
- `BUNDLE-POW BUND <4560 个值>`：棒束功率。
- `GREP: FMAP :: GETVAL 'BURN-INST' i >>V<<`：把第 i 个棒束燃耗取到变量里（导出用）。
- 索引约定：**层优先**，第 c 个通道第 j 层的索引 = (c-1) + 380*(j-1)。

## 工程限制（踩过的坑）
- `TINST` 的 `EDIT 5` 不会打印 4560 全表，只打印被换料通道的 12 个燃耗 → 该路线放弃。
- CLE-2000 单次运行最多执行 **9999 条指令**，超过会被静默截断（计数器 `|>9999`）。
  因此每个值只能占 2 条指令（GREP + 带索引的 ECHO），燃耗和功率必须分两次运行导出。

## 旧实验观察（不能作为状态等价证明）
- `verify_restart.py` 曾观察到两步路径的 Keff/PPF 标量相同或接近；`loop5.py` 曾观察到五步路径的标量接近、燃耗最大偏差约 0.01 MWd/t。
- 这些对照的物理时序并不一致：连续路径把多次 TINST 连在一起，最后才执行一次 MID；逐步续算路径则每一步后都执行 MID（含 FLUD/FLPOW）。因此第二步开始时的 BUND-PW / FMAP 条件不同。
- `loop5.py` 的逐步续算还只写回 BURN，没有写回 BUNDLE-POW；其步长为 0.2+2.7 DAY，也不是 v16 的 0.8+1.2 DAY。
- 所以这些旧输出只说明两种不同计算时序下的标量和燃耗差异较小，**不能证明检查点续算与原生逐步连续计算等价**。历史结果保留，但“已验证两步/五步等价”的表述撤回。

## 已验证缺陷（导致旧长周期结果不可用）
`dd_restart_evaluator.py` 的历史拼装把 `TIME 1.2 DAY` 放在循环外，
第 n 步实际只烧 **0.8n+1.2 天**（180 步名义 360 天，实际 145 天），却做了 n 次换料。
用 n=2/10/20 三点复算，与 `optimization_history_closedloop.csv` 的 Keff/PPF **Δ=0**，确认同源。
影响：closedloop(175/180)、v2(20/180)、早期 120 步等所有长周期曲线。

## 诚实基线（2 天/步，每步换燃耗最高的 4 个通道，30 步）
- Keff 0.99687 → 0.99985（+1.0e-4/步）；PPF 1.3093 → 1.4259，6/30 步超 1.4。
- 每 2 天换 4 个通道时 Keff 每步 +8.3e-5，换 8 个 +8.8e-4 → 换料率 4 个/2 天为合理量级。

## 旧代理模型鉴定（weights.npz，不可用）
- 在自己的训练集上：Keff MAE 0.0197（训练集 Keff 跨度仅 0.0007）、PPF MAE 0.0223。
- 在 30 步真实状态上：Keff MAE 0.145、PPF MAE 0.229，系统性低估，预测 PPF 最高只到 1.256 → 永不可能报出 1.4 超标。
- 三个原因：输入无堆芯状态（仅 4 通道 one-hot）、训练集只有新鲜堆芯一种状态、目标未归一化且无验证集。

## 脚本清单
| 脚本 | 作用 |
|---|---|
| `dump2.py` | 导出 4560 燃耗 + 4560 功率（两次运行，绕开 9999 指令上限） |
| `verify_restart.py` | 两步等价验证 |
| `loop5.py` | 五步等价验证（含全部燃耗比对） |
| `replay_csv.py` | 用旧 CSV 通道序列回放，暴露历史重放的偏差 |
| `check_bug.py` | 用旧公式复算，证明 CSV 来自 0.8n+1.2 天 |
| `scan_k.py` | 换料率扫描（每 2 天换 k 个通道，Keff 每步增量） |
| `baseline30.py` | 诚实基线 30 步（贪心换料） |
| `collect_data.py` | 采集 (状态, 候选) → (Keff, PPF) 真样本，用于重训代理 |
| `tidy.py` | 归档日志到 logs/ |

## 结果文件
`结果/` 下：`step1_burnup.txt`、`step1_bundpw.txt`（导出的状态）、`honest_greedy_baseline.csv`（30 步诚实基线）、
`honest_traj.jsonl`（含每步 380 通道平均燃耗）、`samples.csv` / `states.npz` / `traj4.csv`（训练集采集）。


## 2026-12-05 方法学修订：先匹配物理时序，再判断状态传递

Stage 3 初次审计进一步暴露了同一问题：Native deck 是 TINST1 → TINST2 → MID；checkpoint 路径是 TINST1 → MID → 写回 BURN+POWER → TINST2 → MID。两条路径第二步开始前的功率更新不同，因此 Stage 3 A 组测得的 BURN-INST 差异也不能直接归因于状态传递。

已新增独立脚本 [stage4_state_timing_audit.py](../研究实验/stage4_state_timing_audit.py)，在同一 DONJON 进程的 Native 路径中执行 TINST1 → FLUD/FLPOW1 → TINST2 → FLUD/FLPOW2，再与 BURN+POWER checkpoint 路径比较。脚本使用 v16 的前两步动作和 0.8+1.2 DAY 时序，离线自检通过，尚待真实 DONJON 运行。

在正确时序对照完成前：
- 不宣称 BURN+POWER 检查点通过；
- 不宣称 BURN+POWER 检查点失败；
- 不运行 180 步 checkpoint 闭环；
- 旧两步/五步测试保留为历史记录，但不再作为状态等价证据。

DONJON User Guide IGE–344 说明 TINST 会更新 FMAP，FMAP 中除 BURN-INST 与 BUND-PW 外，还包含 FLMIX、FLMIX-INI、BUND-PW-INI、FLUX-AV、REF-SHIFT、REF-VECTOR、REF-SCHEME、REF-CHAN、REF-RATE 等记录。若匹配时序后仍有差异，再按这些字段逐项审计；目前不预设其中任何一项就是根因。参考：[A User Guide for DONJON Version 5](https://manualzilla.com/doc/6857753/a-user-guide-for-donjon-version5-a.-h%C3%A9bert--d.-sekki--and)，Sec. 3.1、3.13、8.1.2。

## 2026-12-05 Stage 4E：五步递归完整 FMAP 审计

Stage 4D 的完整 FMAP 导出/独立进程导入已扩展为五步递归实测。真实 DONJON 5.0.12 运行 v16 前五步（每步 0.8 DAY → REFUEL → 1.2 DAY，共 10 天）：step 1、2 成功生成完整 FMAP 检查点；step 3、4、5 分别在 TINST 后、当前 MID 前与同进程 Native 路径对照。三步的 4560 项 BURN-INST 和 4560 项 BUND-PW 均逐项一致，非零差异均为 0，最大绝对差均为 0。py_compile、自检和真实 DONJON 实跑全部 PASS。

**当前状态续算判断更新：**不再把 BURN+POWER 数组重建作为主检查点方案；主路线改为完整 FMAP 的 `SEQ_BINARY` 导出/导入。BURN-INST 与 BUND-PW 数组仍作为续算正确性的可观测验收量。此结果只覆盖给定 v16 前五步、10 天和这两个数组，不代表所有 FMAP 记录逐字段已比较，也不等于 180 步/360 天闭环已通过。

详细方法、检查点大小、误差表和复现命令见：[Stage 4E 五步递归完整 FMAP 审计](../研究实验/阶段4E-五步递归完整FMAP审计.md)。下一步先扩展到 10 步/20 天压力测试；保持 180 步闭环冻结。

