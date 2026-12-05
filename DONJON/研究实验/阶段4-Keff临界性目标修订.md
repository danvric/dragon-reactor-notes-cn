# Keff 临界性目标修订与 Stage 3 结果重判

日期：2026-12-05  
适用分支：`research/pso-audit-2026-12-05`  
依据：用户提供的 Stage 3 完整终端输出、Stage 2 的 142 条 DONJON 真算缓存，以及当前 v16/v17 deck 与闭环代码审计。

## 1. 目标函数修订

此前项目总览和 v16/v17 代码注释采用“PPF ≤ 1.40 的候选中取 Keff 最高”。这隐含了 Keff 越高越好的假设，不适合作为通用目标。

有效增殖因子 (K_{eff}) 的临界性解释：

- (K_{eff}<1)：次临界；
- (K_{eff}=1)：临界；
- (K_{eff}>1)：超临界。

若研究目标是临界状态，目标应是减小与 1 的偏差，而不是无条件最大化 Keff。当前模型尚未把液态区控制器（LZC）的动态调节纳入优化，因此先采用保守的阶段性筛选口径：

1. **PPF 硬约束**：沿用当前实验显示精度口径，PPF ≤ 1.3999 才记为确认可行；1.4000 及以上不计为确认可行。该阈值沿用文献口径，不代表机组许可限值。
2. **Keff 临界性约束**：暂将 (K_{eff}≤1) 作为本阶段可接受侧；高于 1 的候选单独标记为“超临界侧”，不得因绝对偏差较小而自动胜出。
3. **排序目标**：在同时满足上述两项的候选中，最小化 (1-K_{eff})，等价于从次临界侧最大化 Keff。
4. **报告指标**：同时报告 PPF 可行数、Keff<1 / =1 / >1 的数量、可行候选的平均 (1-K_{eff})、最佳可行候选的 (1-K_{eff})、平均 PPF 和 PPF 峰值。不可行候选不得混入“可行候选平均临界性误差”。

这是一项用于当前固定控制器模型的研究筛选口径，不是反应堆运行规程，也不能代替包含 LZC 调节、功率控制和其他反馈机制的完整运行模型。后续若建立了控制系统闭环，应重新定义受控状态下的目标和边界。

## 2. Stage 3 数据重判

### 2.1 真实 DONJON 计算范围

- Stage 2 缓存：142 条唯一 DONJON 结果；
- Stage 3 新增：158 条唯一 DONJON 结果；
- 合并去重后：300 条唯一物理评价；
- Stage 2 缓存中的 Keff 范围：0.9964606–0.9970136；
- Stage 3 新增 Keff 范围：0.9964787–0.9969836；
- 两批数据中 (K_{eff}>1) 的结果均为 0 条。

因此，**Stage 3 当前 300 条单步候选全部处于次临界侧**。在这批数据中，按“从次临界侧接近 1”排序，与原先按 Keff 从高到低排序完全一致。原来的排序结果不需要重跑 DONJON，也不因这次目标修订而改变。

### 2.2 现有算法统计的正确解释

Stage 3 每方法跨 seed 的平均 Keff / PPF，是 3 个 seed、每 seed 16 个动作的**全部成功评价结果平均值**，其中包含 PPF 不可行候选。它们不能直接解释为可行候选的平均表现。

本批次可继续保留：
- 每方法每 seed 的可行数量；
- 每组“最佳可行候选”；
- 全部候选的平均 Keff、平均 PPF（必须明确标注为全候选统计）。

本批次不能据此宣布算法赢家。下一次汇总应额外按 PPF 可行集合计算临界性误差，并以相同的候选域、相同 seed 和相同 DONJON 预算比较。

### 2.3 Stage 3 状态审计的设计修正

Stage 3 初次 A 组测得 BURN-INST 1698/4560 项不一致（最大误差 0.001），但事后复查发现对照时序不一致：

- 原生 deck：TINST1 → TINST2 → MID，只在两步 TINST 结束后才做 FLUD/FLPOW；
- checkpoint deck：TINST1 → MID（含 FLUD/FLPOW）→ 写回 BURN+POWER → TINST2 → MID。

因此第二步 TINST 开始时，两条路径的 FMAP/BUND-PW 状态并不相同。该差异可能来自中间功率重算，而不是检查点遗漏状态。**初次 A 组结果不能作为状态续算通过或失败的证据。**

已新增 [stage4_state_timing_audit.py](./stage4_state_timing_audit.py)，把 Native 路径改为 TINST1 → FLUD/FLPOW1 → TINST2 → FLUD/FLPOW2，再与相同物理时序的 BURN+POWER checkpoint 路径比较。离线语法与 deck 时序自检通过，尚未执行真实 DONJON。

若匹配时序后仍有数组差异，再审计 FMAP 内部字段。DONJON User Guide IGE–344 Table 82 列出的 FMAP 记录除 BURN-INST、BUND-PW 外，还包括 FLMIX、FLMIX-INI、BUND-PW-INI、FLUX-AV、REF-SHIFT、REF-VECTOR、REF-SCHEME、REF-CHAN、REF-RATE 等。它们是后续候选检查字段，不是已确认根因。参考：[A User Guide for DONJON Version 5](https://manualzilla.com/doc/6857753/a-user-guide-for-donjon-version5-a.-h%C3%A9bert--d.-sekki--and)，Sec. 3.1 / 3.13 / 8.1.2。

当前继续冻结 180 步 checkpoint 闭环，但理由是**正确的两步等价测试尚未完成**，而不是已经证明 BURN+POWER 检查点不等价。

## 3. v16/v17 旧闭环结果的重新定位

v16/v17 的 180 步末态 Keff 约为 1.003，位于超临界侧。旧结果仍可作为“固定 LZC 液位设定下，原算法产生的数值轨迹”保存和复现，但不能再把末态 Keff 更高解释为优化更好。

v16/v17 的原始代码、CSV、快照和旧报告不覆盖、不删除。后续对比应新增独立版本，不能改写历史实验事实。

在没有动态 LZC 控制模型前，不能把单纯将目标改为 \\(\min |K_{eff}-1|\\) 作为完整修复：绝对值会把 0.99 与 1.01 视为等距，却忽略两者处于临界点的不同侧。本阶段采用“PPF 可行 + Keff 不高于 1 + 从次临界侧逼近 1”的临时口径。

## 4. 下一步工作顺序

1. **先完成 Stage 3 结果表重算**：保留原始真算值，按每方法、每 seed 筛出 PPF 可行且 Keff≤1 的候选，计算可行集的平均临界性误差；不要重跑已缓存的 DONJON 动作。
2. **先执行匹配时序的两步审计**：运行 `stage4_state_timing_audit.py`，不要重跑 Stage 3 的 B 组算法对照。只有这项正确对照仍出现差异，才继续检查 FMAP 内部状态字段。
3. **审计 LZC 控制建模**：确认 DONJON 当前 deck 的 LZC 是否只是固定液位输入、能否通过模型输出或控制步骤调整液位；明确控制变量、约束和反馈时序后，才定义受控临界性目标。
4. **新建临界性目标版本**：不覆盖 v16/v17。先在单步同初态候选集上离线重排，再用 DONJON 真算验证；之后才进行短时动态测试。
5. **恢复长周期研究的前提**：状态传递误差有明确解释并达到预先设定的验收标准，且控制系统建模口径确定后，才进入长周期闭环实验。

## 5. 不变的研究纪律

- DONJON 真算仍是 Keff、PPF 的最终裁判；代理只负责候选排序。
- 不将 3 个候选 seed 当作 3 条独立物理轨迹。
- 不将文献 PPF=1.4 说成 CANDU-6 机组安全许可值。
- 不把固定 LZC 液位模型的 Keff 轨迹直接解释成真实机组控制行为。
- 不更新 main，不合并实验分支，不覆盖 v16/v17。


## 6. 可执行排序器与单元测试

已新增独立模块 [criticality_objective.py](./criticality_objective.py)，不修改 Stage 3 历史运行器或 v16/v17。其排序优先级为：

1. PPF 可行且 Keff≤1：从次临界侧逼近 1；
2. PPF 可行但 Keff>1：标记为复核候选，按超临界幅度最小排序，不得胜过第 1 类；
3. PPF 不可行：先降低 PPF，临界性偏差只作次级排序。

模块还提供 `summarize()`，可计算可行集的平均 (1-K_{eff})，并把 PPF 不可行候选排除在该平均值之外。未引入 Keff 数值容差；应先量化求解器数值不确定度，再决定是否需要容差带。

测试文件：[test_criticality_objective.py](./test_criticality_objective.py)。本地验证：8 项单元测试全部通过，两个文件均通过 `py_compile`。这些是纯 Python 逻辑测试，不是 DONJON 物理验证。


### 6.1 匹配时序审计运行方式

将 [stage4_state_timing_audit.py](./stage4_state_timing_audit.py) 与修正版 [stage3_batch_experiment.py](./stage3_batch_experiment.py) 放在 DONJON 根目录，执行：

```bash
cd /mnt/e/Programming/Ubuntu22/Version5.0/Donjon
python3 -u stage4_state_timing_audit.py
```

该脚本校验 Stage 3 runner 的 SHA-256 和初始状态 SHA-256。先做第二步 TINST 后、第二次 FLUD/FLPOW 前的 BURN/POWER 数组对照，需 12 次 DONJON 调用；只有数组均在 5e−5 内一致，才追加 8 次最终 FLUD/FLPOW 对照，最多 20 次。不写 CSV/log/状态文件；结束或异常时恢复 SetBurnup.c2m、两个 deck 和原始 result。先运行这项审计，不重跑已完成的 158 次算法比较。

## 7. Stage 4D/4E：完整 FMAP 检查点验证

### 7.1 Stage 4D：独立进程恢复

真实 DONJON 5.0.12 已验证完整 FMAP 可用 `SEQ_BINARY` 写出，并在独立进程导入后继续执行 TINST。导入语法为在 FMAP 对象已存在时执行 `FMAP := FMAP FMSCPT1 ;`。相同 TINST 时点的 BURN-INST、BUND-PW 各 4560 项全部一致，最大差值为 0。此结果确认了完整 FMAP 序列化/恢复机制可用。

### 7.2 Stage 4E：五步递归实测

随后运行 [Stage 4E 五步递归完整 FMAP 审计](./阶段4E-五步递归完整FMAP审计.md)。v16 前五步按每步 0.8 DAY → REFUEL → 1.2 DAY 推进，共 10 天。step 1、2 生成完整 FMAP 检查点；step 3、4、5 逐步从上一检查点在独立进程恢复，并在 TINST 后、当前 MID 前与同进程 Native 路径对照。

| 步骤 | BURN-INST 非零差异 | BURN maxΔ | BUND-PW 非零差异 | POWER maxΔ |
|---|---:|---:|---:|---:|
| 3 | 0/4560 | 0 | 0/4560 | 0 |
| 4 | 0/4560 | 0 | 0/4560 | 0 |
| 5 | 0/4560 | 0 | 0/4560 | 0 |

总计 2 次初始检查点生成 + 24 次数组分块对照调用。脚本 py_compile、自检和真实 DONJON 实跑均通过；结束后原始输入文件恢复，临时检查点清理。

**阶段结论：**完整 FMAP 检查点在给定 v16 五步/10 天序列中，能够递归恢复 TINST 所需的 BURN-INST 与 BUND-PW 两个关键数组；step 3–5 均逐项完全一致。这里没有声称所有 FMAP 记录已逐字段对比，也没有声称 Keff/PPF 或 180 步/360 天闭环已验证。

### 7.3 Stage 4F：十步/20 天递归实测

Stage 4F 已在 DONJON 5.0.12 实际运行通过。动作源为与研究分支一致的 v16 CSV 前十步，Git blob SHA-1 校验通过；时序为每步 `0.8 DAY → REFUEL → 1.2 DAY`。Native 同一进程连续推进，Restart 每步独立导入前一份完整 FMAP。

| 步骤 | BURN-INST 非零差异 | BURN maxΔ | BUND-PW 非零差异 | POWER maxΔ |
|---|---:|---:|---:|---:|
| 3 | 0/4560 | 0 | 0/4560 | 0 |
| 4 | 0/4560 | 0 | 0/4560 | 0 |
| 5 | 0/4560 | 0 | 0/4560 | 0 |
| 6 | 0/4560 | 0 | 0/4560 | 0 |
| 7 | 0/4560 | 0 | 0/4560 | 0 |
| 8 | 0/4560 | 0 | 0/4560 | 0 |
| 9 | 0/4560 | 0 | 0/4560 | 0 |
| 10 | 0/4560 | 0 | 0/4560 | 0 |

8 个对照点合计 72,960 个标量值，全部逐项一致，最大差值为 0。完整 FMAP_10 大小 922,480 bytes，SHA-256 为 `6e7d2a5a1bea944ba159a2f3d21e9c79271da3a46968a78a7b5dccf8f198a7de`。程序结束时恢复了 `SetBurnup.c2m`、两个 `Candu6.x2m` 与原始 `Candu6.result`，清理临时检查点。

**Stage 4D–4F 的工程结论：**完整 FMAP `SEQ_BINARY` 检查点已通过独立进程恢复、五步/10 天和十步/20 天递归状态对照。可以结项 20 天窗口内的完整 FMAP 状态续算工程验证。这里比较的仍是 BURN-INST、BUND-PW 两组 4560 项数组，不是 FMAP 所有记录逐字段导出的全量差分，也不等于 180 步/360 天新目标闭环或动态 LZC 验证。

### 7.4 FMAP 名称与来源澄清

FMAP 是 DONJON 自身的燃料组件映射数据结构，不是霍小东的算法或独立软件。DONJON 官方 IGE–344 第 9.1 节将 `/fmap/` 定义为保存燃料束映射及功率、平均通量、控制区、燃耗、换料方案等信息的数据结构；第 3.13 节说明 TINST 更新输入的 FMAP 对象。霍小东、谢仲生 2005 年论文讨论的是 BPANN 预测器与 GA 换料通道选择方法，属于优化算法层，两者不冲突。

