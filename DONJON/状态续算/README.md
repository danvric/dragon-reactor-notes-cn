# 状态续算（state transfer）—— 解决“历史重算导致每步越来越慢”

## 当前主路线与历史局部写回路线

**当前主路线：完整 FMAP 的 `SEQ_BINARY` 导出/导入检查点。** 它保留 DONJON FMAP 对象及其记录，而不是只重建 4560 项 BURN 或 BURN+POWER 数组。Stage 4D 已验证独立进程恢复；Stage 4E 五步/10 天递归审计 PASS；Stage 4F 已在十步/20 天递归链中实测 step 3–10 的 BURN-INST 与 BUND-PW 各 4560 项全部逐项一致，最大差值为 0。

历史 `RESINI` 数组写回和 `evaluate_restart` 仍作为早期性能探索与负向方法学记录保留。数组重建只覆盖 FMAP 的部分状态，**不再作为完整状态续算的最终 checkpoint 方案**。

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

Stage 3 初次状态审计因 Native 路径和 checkpoint 路径在两步 TINST 之间的 FLUD/FLPOW 时序不一致，第二步开始时的 BUND-PW/FMAP 条件不同。该组 BURN-INST 差异不能归因于状态传递；原有“通过/失败”判断均撤回。

### Stage 4D：完整 FMAP 独立进程恢复

在 DONJON 5.0.12 用户环境中，完整 FMAP 已通过 `SEQ_BINARY` 导出，并在独立进程导入后继续执行 TINST。导入采用已实测语法 `FMAP := FMAP FMSCPT1 ;`；检查点声明带 `FILE` 属性，避免 CLE-2000 清理。对照点的 BURN-INST 与 BUND-PW 各 4560 项均逐项一致，最大差值为 0。

### Stage 4E：五步递归完整 FMAP

v16 前五步、每步 `0.8 DAY → REFUEL → 1.2 DAY`，共 10 天。step 1、2 建立检查点；step 3–5 每步从前一完整 FMAP 检查点独立恢复，并在 TINST 后、当前 MID 前与同进程 Native 路径比较。三步的 BURN-INST 和 BUND-PW 各 4560 项均完全一致，最大差值均为 0。此结论只覆盖两组关键数组，不是 FMAP 所有记录逐字段差分。

### Stage 4F：十步/20 天递归审计（真实 DONJON PASS）

运行结果：step 3–10 的 BURN-INST 和 BUND-PW 共 72,960 个数值全部与 Native 路径逐项一致，最大差值均为 0。FMAP_10 大小 922,480 bytes，SHA-256 为 `6e7d2a5a1bea944ba159a2f3d21e9c79271da3a46968a78a7b5dccf8f198a7de`；正常结束时 `SetBurnup.c2m`、两个 `Candu6.x2m`、原始 `Candu6.result` 恢复，临时检查点清理。

脚本 [stage4f_ten_step_fmap_chain_audit.py](../研究实验/stage4f_ten_step_fmap_chain_audit.py) 已在 DONJON 5.0.12 真实执行通过。v16 前十步 CSV 的 Git blob SHA 与动作序列校验通过；最多 66 次 DONJON 调用全部完成。step 3–10 的两组 4560 项数组均逐项一致，非零差异为 0/4560，最大差值为 0。8 个对照点合计 72,960 个标量值。运行说明见[这里](../研究实验/运行说明_Stage4F十步递归FMAP审计.md)，阶段报告见[这里](../研究实验/阶段4F-十步递归完整FMAP审计.md)。

**结论边界：** Stage 4D–4F 已证明完整 FMAP 检查点机制在独立进程和 v16 前十步/20 天递归窗口内，能够恢复并保持 BURN-INST、BUND-PW 两组关键数组的逐项一致。它们不代表 FMAP 所有字段均已独立导出并逐字段比较，也不等于 180 步/360 天新目标闭环、动态 LZC 控制或机组安全边界验证。
