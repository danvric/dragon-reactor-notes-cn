# 阶段 3：PSO 实现审计与公平基线设计

> **状态：旧实现审计完成；新离散 PSO 已实现并完成同预算 DONJON 单步实跑。** 初次 A 组状态续算对照发现物理计算时序不匹配，不能据此判定状态传递通过或失败；正确时序审计待执行。

## 1. 审计目标

阶段 2 已在相同 v16 候选域中比较 pool-random、Ridge-PPF、Ridge-Keff。下一步需要建立一个可复现、离散约束正确、真实 DONJON 预算明确的 PSO 对照。

本次审计回答：
1. 仓库中旧 PSO 是否是正确的四通道离散 PSO？
2. 旧 BP+PSO 闭环是否能作为真实 DONJON 约束优化的基线？
3. 新 PSO 基线必须固定哪些条件？

## 2. 检查的源文件与版本

| 文件 | Git blob SHA-1 | 审计对象 |
|---|---|---|
| [自动化/pso_optimizer.py](../自动化/pso_optimizer.py) | `7d4fdcc93ec1a91b882964a1a97f8ed065a329a3` | 20 粒子 × 20 代的单步纯 DONJON PSO |
| [自动化/auto_run.py](../自动化/auto_run.py) | `c93bc33cbd89a133dcb290f63950cc1c13eb4d37` | 旧单步 DONJON evaluator |
| [多时间步/ai_accelerator/main_360_pso.py](../多时间步/ai_accelerator/main_360_pso.py) | `c918b0dd4b3a3e3f2199d0fd4798165c42dd2d4b` | BP 代理辅助的多步 PSO 闭环 |
| [多时间步/ai_accelerator/dd_restart_evaluator.py](../多时间步/ai_accelerator/dd_restart_evaluator.py) | `08d5d93520605729a396969ee7d99bd8eed33e1b` | 旧动态历史重放 evaluator |
| [多时间步/ai_accelerator/predict_numpy.py](../多时间步/ai_accelerator/predict_numpy.py) | `467d6823bceac7b312cbe72a8a9aadfba76efbb2` | 旧 BP 模型推理输入 |
| [多时间步/ai_accelerator/train_bp.py](../多时间步/ai_accelerator/train_bp.py) | `7c578973e2aee00ceef4486998d403bb634daa99` | 旧 BP 模型训练 |
| [多时间步/ai_accelerator/generate_dataset.py](../多时间步/ai_accelerator/generate_dataset.py) | `0277c7cdbf462d463b1e00fbef7650c0176e078a` | 旧数据集生成 |

文件版本来自本分支继承的项目源码。审计只读这些文件，没有修改或覆盖旧 PSO、BP+PSO、v16/v17。

## 3. 单步纯 PSO：不能直接作为有效的离散 PSO 基线

### 3.1 粒子表示与速度更新不匹配

旧代码把一个动作表示为四个通道索引组成的列表 `pos=[i_1,i_2,i_3,i_4]`，随后使用连续数值 PSO 公式：

```text
v[i] = w*v[i] + c1*r1*(p_best[i]-pos[i]) + c2*r2*(g_best[i]-pos[i])
pos[i] = int(pos[i] + v[i])
```

这有两个问题：

- 通道索引是类别标识，不是具有连续距离意义的物理坐标。索引相差 1 不代表两个通道在堆芯中的物理距离、燃耗或换料效果相近。
- 更新后使用 `list(set(pos))` 去重，再随机补足缺失通道。集合转换不保证保留原来的坐标顺序；但速度、个体最优和全局最优仍按列表的第 1、2、3、4 位逐维相减。维度与通道身份可能错位，速度不再具有稳定的坐标含义。

因此，代码借用了连续 PSO 的公式形式，但位置空间是离散通道组合，缺少正确的离散速度/位置算子。它不能直接作为经过验证的四通道离散 PSO。

### 3.2 计算预算与物理条件不同

- 默认 20 粒子 × 20 代，每代对所有粒子调用一次 `evaluate`，名义上是 **400 次 DONJON 调用**。代码没有按动作去重缓存，重复粒子也会重复真算。
- 搜索空间是全部 380 个通道，没有限制到阶段 2 的 top-30 / 0.72 热度和候选域。
- `auto_run.py` 对每个通道固定写入 `REFUEL ... 8`，没有沿用 v16/阶段 2 的逐通道方向规则。
- deck 时间是 `0.2 DAY + 2.7 DAY`，即 2.9 天；阶段 2 的物理条件是 `0.8 DAY → REFUEL → 1.2 DAY`，即 2 天。二者不能直接比较。
- 没有固定 random seed，旧结果难以严格复现。

### 3.3 运行安全与错误处理不足

`auto_run.py` 会覆盖 `data/Candu6.x2m`、删除原 `Candu6.result` 并写入 `temp_run.log`；没有超时、没有检查 DONJON 返回码，也没有在异常或结束时恢复原始文件。PSO 本体另写 `pso_history.csv`。这与当前实验的输入保护及终端直接输出要求不一致。

**单步纯 PSO 审计结论：** 旧代码可以作为历史探索记录保留，但不能原样用于阶段 2 的公平对照；需要重新定义离散表示、预算、候选域和 DONJON evaluator。

## 4. 旧 BP+PSO 闭环：不作为本轮 PSO 基线

### 4.1 PSO 迭代主要查询代理，不是真算 900 次

`main_360_pso.py` 默认每次搜索 30 粒子 × 30 代，粒子内部调用的是 `predict()`，不是 DONJON。每次搜索完成后才调用 `evaluate_restart()` 做一次真实校验，每个时间步最多重试 5 次。因此名义上每个时间步最多 5 次 DONJON 真算，180 步最坏可达 900 次真算；30 × 30 是代理预测调用数，不应误记为每步 900 次 DONJON。

该程序同样在位置更新后使用 `list(set(pos))`，有上述离散位置维度失序问题。

### 4.2 代理输入缺少堆芯状态

`predict_numpy.py` 将 4 个通道按位置编码为 `4 × 380 = 1520` 维 one-hot 特征，只输入所选通道，不输入当前 4560 个棒束的燃耗/功率状态。训练脚本 `train_bp.py` 也只用这些通道 one-hot 作为输入，并在训练集上直接优化 MSE，没有独立验证/测试集，也没有目标尺度处理。

阶段 2 的候选域把动作定义为四通道组合；但旧模型将第 1、2、3、4 个输入通道放入不同 one-hot 区块，`generate_dataset.py` 的重复检测也使用未排序的索引元组，因此模型对输入排列敏感。若 DONJON 中同一步多条 REFUEL 指令的顺序不改变物理结果，那么相同通道集合的不同排列会成为同一物理动作的多个模型编码；这一点仍应以顺序置换的 DONJON 对照确认。新基线必须先统一动作顺序语义，再决定采用无序集合编码还是有序序列编码。

项目已有 [状态续算审计](../状态续算/README.md) 记录旧 `weights.npz` 在 30 步真实状态上的误差：Keff MAE 0.145、PPF MAE 0.229，且预测 PPF 最高只有 1.256，无法识别 PPF 1.4 超线。这一代理不能承担 PPF 安全筛选。

### 4.3 数据生成入口不完整

仓库中的 `generate_dataset.py` 导入 `dd_evaluator`，但仓库没有对应的 `dd_evaluator.py`；根目录 [DONJON/README.md](../README.md) 的排错说明也承认需要把导入改为 `from auto_run import evaluate`。然而 `auto_run.py` 使用的是 0.2 + 2.7 天 deck，故照抄该修复会引入与阶段 2 不同的物理计算条件。旧数据集生成流程不能按当前仓库原样复现。

### 4.4 旧 360 天结果已有独立时间公式缺陷

`dd_restart_evaluator.py` 把 `TIME 1.2 DAY` 放在历史循环外。历史有 n 步时，实际燃耗时间是 `0.8n + 1.2` 天，而不是 `2n` 天。180 步名义 360 天，实际只有 145.2 天，却执行了 180 次换料。该缺陷已在 [状态续算审计报告](../状态续算/README.md) 记录，并通过历史结果复算验证。因此旧闭环结果不能作为正确 360 天动态性能证据。

另外，代理 fitness 使用 PPF 1.35 作为惩罚阈值，而真实接受条件使用 PPF ≤ 1.4；如果 5 次重试仍未达到接受条件，程序仍会把最后结果写入 CSV 并继续。这不是严格可行性保证。

**BP+PSO 审计结论：** 保留为早期代理辅助探索的历史记录，不复用旧权重作为新 PSO 的评价依据，也不把旧闭环曲线用作真实 360 天对照。

## 5. 新 PSO 公平对照必须固定的条件

新实现应作为独立脚本，不覆盖旧程序，并与阶段 2 的实验条件一致：

| 项目 | 固定条件 |
|---|---|
| 初始状态 | `SetBurnup_orig.c2m`，SHA-256 `5def67be80e094c4504e75cb7429dfbd317b954bbc6e9c1565d3d41ab3d7df52` |
| v16 参数来源 | `ai_loop16.py` 的 Git blob SHA-1 `c3f6f30c271e4186006a34ebfbc860e60bd7674c` |
| 候选域 | 每个 seed 用同一 v16 top-30 / 热度和 ≥0.72 规则生成候选域 |
| 动作约束 | 恰好 4 个互不重复通道；逐通道方向采用 v16 规则 |
| 物理步长 | 0.8 DAY → REFUEL → 1.2 DAY |
| DONJON 预算 | 每 seed 最多 16 个唯一动作，与阶段 2 每方法 16 个动作对齐 |
| 随机性 | 固定并单独记录候选抽样 seed 与 PSO seed |
| 约束判定 | 只用 DONJON 真算 PPF；显示值 ≤1.3999 记为可行，1.4000 记为边界 |
| 评价 | 可行数、平均 Keff、平均 PPF、最佳可行 Keff、重复/缓存次数 |
| 文件保护 | 每次从同一不可变初态启动；退出或异常时逐字节恢复输入/输出文件；不写额外 CSV/日志 |

离散 PSO 必须使用明确的离散位置与更新定义，保证每个粒子始终是 4 个唯一通道，并且每次更新后仍落在候选域中。禁止继续用“通道索引差值 + list(set())”代替离散位置算子。

**算法实现之前**，还需把位置更新、候选域投影、重复动作处理和 16 次真算预算写成独立单元测试；先用假 DONJON evaluator 验证，再进入真实计算。

## 6. 阶段结论

1. 旧单步纯 PSO 的离散表示与位置更新不匹配，且候选域、方向、燃耗时间和预算都不同于阶段 2，不能直接比较。
2. 旧 BP+PSO 使用无状态 one-hot 代理，数据入口不完整，历史重放的时间公式也错误，不能作为有效动态闭环 PSO 基线。
3. 不删除、不覆盖旧代码；新建离散 PSO 实现和独立实验脚本。
4. 新 PSO 的唯一有效对照应是：同初态、同候选域、同方向规则、同 2 天物理步长、同每 seed 16 次真实 DONJON 预算，与阶段 2 的 pool-random / Ridge-PPF / Ridge-Keff 比较。

本报告是源代码审计与实验设计，不表示新 PSO 已经实现或通过真实 DONJON 验证。


## 7. 阶段 3 集成实跑批次（运行器已交付，等待真实 DONJON 输出）

本次运行器把“状态续算诊断”和“单步算法比较”放在同一批次，但独立报告、独立判断。所有 DONJON 动作从固定初始状态独立起算，避免把尚未通过的 checkpoint 续算结果带入算法比较。

### 7.1 A 组：两步状态传递差分

固定使用主线 v16 的前两步动作：

| 步骤 | 通道 | 方向 |
|---|---|---|
| 1 | U10、U13、N14、L10 | -8、+8、+8、+8 |
| 2 | J07、K16、H09、N09 | -8、-8、+8、-8 |

流程：
1. 从固定初态执行第 1 步并分别导出完整 4560 项 BURN-INST、BUND-PW。
2. 生成完整 BURN+POWER 检查点和旧式 BURN-only 检查点。
3. 三条路径分别推进第 2 步：native 连续两步、完整 BURN+POWER 写回、仅 BURN 写回。
4. 比较最终 Keff、PPF，以及两组 4560 项完整数组的非零差异数、超过 5e-5 的数量、最大误差、平均绝对误差和 RMSE。

每个字段使用 2280+2280 分块导出，避免单个 CLE-2000 deck 超过指令数限制。四种状态导出场景各运行 4 次（BURN、POWER 各 2 个分块），此组最多 16 次 DONJON。脚本与仓库既有 loop5 的“每个换料步单独一个 TINST 调用”结构保持一致。

### 7.2 B 组：同候选域、等真实计算预算的算法对照

固定条件：初始状态 SHA-256 `5def67be80e094c4504e75cb7429dfbd317b954bbc6e9c1565d3d41ab3d7df52`；v16 Git blob SHA-1 `c3f6f30c271e4186006a34ebfbc860e60bd7674c`；top-30 / 热度和 ≥0.72 候选域；3 个候选抽样 seed（11、22、33）；每方法每 seed 16 个唯一动作；0.8 DAY → REFUEL 四通道 → 1.2 DAY。

Stage 2 的 3 种旧方法结果直接读取本分支的 142 条 DONJON 真算缓存，不重复消耗 DONJON 预算。本批新增 5 种方法：

| 新方法 | 每 seed 真算预算 | 方法区别 |
|---|---:|---|
| discrete-PSO-random | 16 | 4 粒子 × 4 代；随机初始粒子；二进制 30 通道子集表示；每次更新投影到同一合法四通道候选域 |
| discrete-PSO-Ridge | 16 | 同一离散 PSO 更新，但用 top-4 / Ridge-Keff / Ridge-PPF 结果初始化粒子，单独衡量 Ridge 初始化的价值 |
| ridge-local | 16 | 4 条单换一通道局部搜索链；候选邻居由 Ridge-Keff 排序，但是否接受移动由 DONJON 真算目标决定 |
| ridge-pareto | 16 | 从 Ridge 预测的 Keff 高、PPF 低 Pareto 前沿选点；每个点仍由 DONJON 真算核验 |
| ridge-Keff-diverse | 16 | 优先高预测 Keff，同时限制候选之间通道重叠，降低只集中在同一局部组合的风险 |

五种新方法合计最多 240 组策略分配；重复动作和 Stage 2 缓存命中会复用结果，因此新增 DONJON 真算次数不超过 240。每个 seed 的候选域相同；三个 seed 仍只是抽样变化，不是三个独立物理初态。

可行性判定继续使用 DONJON 显示精度口径：PPF ≤1.3999 记为确认可行，1.4000 记为边界；选择顺序采用“可行优先，其次最大 Keff；不可行时优先较低 PPF”。模型预测不直接判定约束。

### 7.3 C 组：REFUEL 指令顺序探针

选取 Stage 2 缓存中的一个动作，保持通道及方向不变，仅反转四条 REFUEL 指令顺序，再运行一次真实 DONJON。该项只检查一个组合，不能据此推断所有动作对顺序均不敏感。

### 7.4 本批预算上限和文件保护

- 状态传递组：最多 16 次 DONJON。
- 新算法组：最多 240 次唯一动作分配，实际新增真算会因缓存命中与跨方法重复而减少。
- 顺序探针：1 次 DONJON。
- 全批次理论上限：257 次 DONJON；不是要求一定跑满 257 次。
- Stage 2 的 142 条真实结果不会重跑。
- 运行前锁定初态与 v16 源码指纹；如果指纹、候选分配或 Stage 2 缓存任一不匹配，将在第一次 DONJON 调用前中止。
- 不创建 CSV、日志或状态文件。运行时临时覆盖的 `SetBurnup.c2m`、两个 `Candu6.x2m` 和原始 `Linux_x86_64/Candu6.result`，都会在正常结束、异常或 Ctrl-C 时从运行前快照恢复。
- 不运行 180 步闭环，不修改旧 v16/v17、旧 BP+PSO 或 main。

### 7.5 本地运行与自检

运行器文件：`stage3_batch_experiment.py`  
SHA-256（修正版）：`f97cc10e0339172e362e7305620d65f666321af605c0229df3d2c4d84d5c1d56`  
Python 语法检查和离线自检均已通过；这些检查不替代真实 DONJON 运行。

把运行器与本目录下的 `stage2_donjon_cache.json` 放在一起，然后在 DONJON 根目录运行：

```bash
python3 -u /path/to/研究实验/stage3_batch_experiment.py
```

若直接把两个文件复制到 DONJON 根目录：

```bash
cd /mnt/e/Programming/Ubuntu22/Version5.0/Donjon
python3 -u stage3_batch_experiment.py
```

脚本默认一次性执行 A、B、C 三组。只有确实要单独拆开时才使用 `--skip-state-audit`、`--skip-search` 或 `--skip-permutation`。首次运行建议不要跳过任何组。

### 7.6 本批次要回答的决策问题

1. BURN+POWER 完整写回能否将两步最终状态数组误差压到 5e-5 以内？若不能，状态传递仍不是可靠基础设施，继续定位 DONJON 状态字段/计算时序，不启动长周期闭环。
2. 随机起点离散 PSO 是否比同预算随机抽样更好？若只有 Ridge 初始化的 PSO 有收益，则把它定义为 Ridge-PSO 混合策略，而不是独立 PSO 优势。
3. 真算反馈局部搜索是否比纯 Ridge shortlist 更稳定？Pareto 与多样性筛选是否改善 Keff/PPF 取舍？
4. 若各新方法都不优于 Stage 2 基线，则不扩大昂贵的 PSO 搜索预算，回到候选生成和状态特征设计；不能用单次最佳 Keff 宣布算法胜出。

**状态：运行器已完成离线自检，尚未在用户的真实 DONJON 环境运行。** 运行结果必须按 A、B、C 三组分别解释，不把单步候选排名结果写成 360 天闭环证明。


### 7.7 首次实跑失败原因与修复记录（2026-12-05）

首次执行时，A 组第一次状态导出与 B 组第一次新算法真算均出现：

```text
cle2000_c: LINKED_LIST *CPOFUEL* IS NOT DEFINED(2)
DONJON: kernel error (code=666)
```

原因已定位：本批脚本的静态 `MID` deck 模板在

```text
LINKED_LIST CPOFUEL ;
SEQ_ASCII CELNAT ;
```

之后漏掉了原始 v16 / 既有 DONJON deck 必需的定义：

```text
CPOFUEL := CELNAT ;
```

而后续 `MACROFUEL := CRE: CPOFUEL FMAP ...` 直接使用了未定义对象。它是脚本模板缺行，不是 RESINI 数据、状态传递算法或搜索算法的问题。

修复措施：
1. 在 Stage 3 的 `MID` 模板中补上 `CPOFUEL := CELNAT ;`，与仓库原始 v16 / 状态续算脚本中的对象定义一致。
2. 在离线 `self_test()` 中增加 deck 断言，要求该定义恰好出现一次，并位于 `MACROFUEL` 使用前。
3. 已通过 `python -m py_compile` 与 `python3 stage3_batch_experiment.py --self-test-only`；两项均 PASS。

修正版脚本 SHA-256：

`f97cc10e0339172e362e7305620d65f666321af605c0229df3d2c4d84d5c1d56`

**实跑状态：** 首次运行未产生有效 A 组状态等价结论，也未产生有效的新算法 DONJON 结果。第一次 B 组新动作已在同一模板缺陷处失败；不得将其计入有效物理评估。修正版尚未在真实 DONJON 环境重跑。


### 7.8 修正版运行器实跑结果（2026-12-05）

修复 `CPOFUEL := CELNAT ;` 缺行后的运行器已完成 A、B、C 三组真实 DONJON 实验。Stage 2 的 142 条缓存结果全部命中，不重跑旧基线；新增 158 条唯一 DONJON 调用。策略分配 240 组，缓存命中 66 组，方法间复用 16 组。合并 Stage 2 后共有 300 条唯一物理评价。

#### A 组：初次状态续算差分（事后判定：物理时序不匹配，不能作为等价性结论）

初次运行记录保留如下：

| 比较 | Keff 差 | PPF 差 | BURN-INST 差异 | BUND-PW 差异 |
|---|---:|---:|---:|---:|
| 原生两次 TINST 连续执行 vs BURN+POWER checkpoint | −1e−7 | 0.0001 | 1698/4560 非零；1677 项 >5e−5；max 0.001；RMSE 0.00056337838 | 0/4560；max 0 |
| 同上 vs BURN-only checkpoint | −1e−7 | 0.0001 | 同上 | 0/4560；max 0 |

但复查运行器构造后发现，两条路径在第二次 TINST 前的物理计算时序不同：

- “原生两步”由 `build_deck([STEP1, STEP2])` 构造：TINST1 → TINST2 → MID。两次 TINST 之间没有 FLUD/FLPOW 更新。
- “检查点路径”先运行 TINST1 → MID（含 FLUD/FLPOW），导出 BURN/POWER；再从 RESINI 写回状态运行 TINST2 → MID。

因此，第二步 TINST 使用的 FMAP/BUND-PW 条件并不相同。此前观察到的 BURN 差异可能由中间功率重算时序造成，不能直接归因于检查点遗漏状态。**这组数据不构成状态续算通过证据，也不构成状态续算失败证据。**

#### 7.9 A 组实验设计修正与下一次审计

新增独立运行器：[stage4_state_timing_audit.py](./stage4_state_timing_audit.py)。它先比较第二步 TINST 后、第二次 FLUD/FLPOW 前的 BURN/POWER 数组，避免把第二次通量求解差异混入状态传递判断；只有这一步数组通过，才追加最终 FLUD/FLPOW 对照。Native 路径改为：

`TINST1 → FLUD/FLPOW1 → TINST2 → FLUD/FLPOW2`

Checkpoint 路径改为：

`TINST1 → FLUD/FLPOW1 → RESINI(BURN+POWER) → TINST2 → FLUD/FLPOW2`

两条路径在第二步开始前都完成第一步的通量/功率更新。Native 路径在同一 DONJON 进程中保留 FMAP 与 FLUX；根据 DONJON User Guide 的迭代示例，第二次通量求解使用 `FLUD: FLUX SYSTEM TRACK` 更新已有 FLUX，并在中间步骤删除临时 MACRO、SYSTEM、POWER 等对象，保留 FMAP/FLUX。

该运行器依赖同目录的修正版 `stage3_batch_experiment.py`，并校验其 SHA-256 为 `f97cc10e0339172e362e7305620d65f666321af605c0229df3d2c4d84d5c1d56`。离线语法检查和 deck 时序自检通过；尚未在真实 DONJON 环境执行。

**执行命令：**

```bash
cd /mnt/e/Programming/Ubuntu22/Version5.0/Donjon
python3 -u stage4_state_timing_audit.py
```

先执行 12 次 DONJON 调用（第一步检查点源 4 次、Native 第二步 TINST 后 4 次、Restart 第二步 TINST 后 4 次）；只有 TINST 后 BURN/POWER 均在 5e−5 内一致，才追加 8 次最终 FLUD/FLPOW 对照，最多 20 次。脚本不创建 CSV/log/状态文件，退出或异常时恢复保护文件。

若匹配时序后 BURN/POWER 全数组差异仍超过 5e−5，再进入 FMAP 内部字段审计。DONJON User Guide IGE–344 的 Table 82 显示 FMAP 除 BURN-INST、BUND-PW 外，还包含 FLMIX、FLMIX-INI、BUND-PW-INI、FLUX-AV、REF-SHIFT、REF-VECTOR、REF-SCHEME、REF-CHAN、REF-RATE 等记录；这些是后续可检查的候选字段，不代表已经确认它们是本次差异根因。参考：[A User Guide for DONJON Version 5](https://manualzilla.com/doc/6857753/a-user-guide-for-donjon-version5-a.-h%C3%A9bert--d.-sekki--and)，Sec. 3.1 / 3.13 / 8.1.2。

**当前决定：** 暂不扩大状态续算步数，也不运行 180 步 checkpoint 闭环；先执行匹配时序的两步审计。

#### B 组：同候选域、等预算搜索算法对照

每方法每 seed 16 个唯一动作，3 个 seed，共 48 个动作分配。Stage 2 基线从缓存读取；新方法均由 DONJON 真算验证。跨 seed 等权平均如下：

| 方法 | 平均 Keff（全部候选） | 平均 PPF（全部候选） | PPF 可行数 |
|---|---:|---:|---:|
| pool-random | 0.9967705 | 1.3331 | 46/48 |
| ridge-PPF | 0.9966429 | 1.3310 | 46/48 |
| ridge-Keff | 0.9969340 | 1.3459 | 46/48 |
| discrete-PSO-random | 0.9967939 | 1.3342 | 46/48 |
| discrete-PSO-Ridge | 0.9968259 | 1.3342 | 46/48 |
| ridge-local | 0.9968109 | 1.3313 | 47/48 |
| ridge-pareto | 0.9968062 | 1.3325 | 47/48 |
| ridge-Keff-diverse | 0.9969172 | 1.3459 | 47/48 |

注意：平均 Keff / PPF 是每组全部成功候选的均值，包含 PPF 不可行候选；不能把它解释成可行候选平均表现。当前输出只打印每组最佳可行候选和可行数量，未输出可行集均值。因此本表用于描述搜索结果分布，不足以宣布算法赢家。

#### Keff 临界性目标的事后核对

对 Stage 2 缓存和 Stage 3 新增的 158 条 DONJON 输出逐条检查：

- Stage 2 缓存 142 条：Keff 范围 0.9964606–0.9970136，Keff>1 数量为 0；
- Stage 3 新增 158 条：Keff 范围 0.9964787–0.9969836，Keff>1 数量为 0；
- 合计 300 条唯一物理评价：Keff>1 数量为 0。

因此，本批所有候选均在次临界侧。对本批数据而言，PPF 可行后最大化 Keff，与从次临界侧最小化 (1−Keff) 的排序完全一致；**这只说明本批排序不变，不代表 Keff 越高是普遍正确目标**。未来若出现 Keff>1 的候选，必须单独标记，不能与次临界候选直接按 Keff 大小混排。

#### C 组：REFUEL 顺序置换

动作 U13、M17、O01、U15 与反向顺序的结果均为 Keff=0.9966347、PPF=1.3694，显示精度下 ΔK=0、ΔPPF=0。该证据只覆盖这一组动作，不足以证明任意 REFUEL 指令顺序都不影响结果。

#### 本批结论边界

1. 新离散 PSO 及其 Ridge 初始化变体已完成实现自检和真实 DONJON 单步预算测试；不能据此称其优于其他方法。
2. 现有平均指标包含不可行候选；需要离线补算每方法、每 seed 的可行集临界性统计，才能做严谨排序。
3. 三个 seed 只改变初始候选抽样，物理初态相同，不是三条独立堆芯轨迹。
4. 单步候选对照不证明动态 360 天闭环性能。
5. A 组完整状态传递未通过，长周期 checkpoint 闭环继续冻结。
