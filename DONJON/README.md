# CANDU-6 连续换料优化 · 操作手册

用 DONJON 做 CANDU-6 长周期连续换料优化。下面按顺序做，一步一条命令。

> **先看这里（30 秒选路线）**
>
> - 想要结论、现在做到哪一步 → [`项目总览.md`](./项目总览.md)
> - 想从头复现本轮结果 → [`换料闭环/复现指南.md`](./换料闭环/复现指南.md)
> - 想知道每条结论凭什么 → [`换料闭环/证据表.md`](./换料闭环/证据表.md)
> - 想看每个阶段干了什么 → [`SOMESTUFFS/README.md`](./SOMESTUFFS/README.md)
> - 想看正在进行、与主线隔离的算法实验 → [`研究实验/README.md`](./研究实验/README.md)
> - 只想照着敲命令 → 往下看本文档
>
> 本文档一~七节是**前 8 个阶段**（单周期 PSO/GA/DBO、多步串联、旧 BP 闭环）；
> **本轮 v11~v17 的最新结果在 `换料闭环/`，直接看第八节。**


---

## 一、先确认这三样在

- DONJON 5 装好，`~/Version5_evn/Donjon/` 里有 `rdonjon`
- 官方算例在：`data/Candu6.x2m`
- Python 3 装好

装 Python 库：

```bash
python3 -m pip install numpy pandas matplotlib
```

---

## 二、放文件（只做一次）

把第一行的路径换成你自己的仓库路径，然后整段粘贴：

```bash
cd ~/Version5_evn/Donjon
REPO=/你的仓库路径/DONJON
cp -r $REPO/自动化 .
cp -r $REPO/DBO .
cp -r $REPO/多时间步 .
cp $REPO/channels_list.txt .
cp $REPO/check_env.py .
cp $REPO/requirements.txt .
cp $REPO/SOMESTUFFS/Material/BP/dataset.csv 多时间步/ai_accelerator/
cp $REPO/SOMESTUFFS/Material/BP/weights.npz 多时间步/ai_accelerator/
cp data/Candu6.x2m data/Candu6.x2m.bak
```

仓库里没有 `channels_list.txt` 时，上面那条换成：

```bash
python3 自动化/extract_from_c2m.py
```

**每开一个新终端，先执行这一行：**

```bash
export PYTHONPATH=$PWD/自动化:$PWD/多时间步/ai_accelerator:$PWD/多时间步/Continuous_360
```

---

## 三、检查能不能跑

```bash
python3 check_env.py
```

全绿就往下走；有红字照红字做。

```bash
python3 -c "from auto_run import evaluate; print(evaluate(['U11','R20','P06','K07']))"
```

打印出 `(0.9961516, 1.2999, ...)` 就是通了，约 4 秒。

---

## 四、跑实验

都在 `~/Version5_evn/Donjon` 下执行。想跑哪个跑哪个。

### 1. 单步 PSO（约 25 分钟）

```bash
python3 自动化/pso_optimizer.py
```

产出 `pso_history.csv`

### 2. 单步 GA（约 25 分钟）

```bash
python3 自动化/ga_optimizer.py
```

产出 `ga_history.csv`

### 3. 单步 DBO（约 25 分钟）

```bash
python3 DBO/dbo_optimizer.py
```

产出 `dbo_history.csv`

### 4. 30 天多步模拟（约 8 分钟）

```bash
python3 多时间步/Continuous_360/main_360_pso.py
```

产出 `daily_optimization_history.csv`

### 5. 360 天主结果（约 20 分钟）

```bash
python3 多时间步/ai_accelerator/main_360_pso.py
```

产出 `optimization_history_closedloop.csv`

### 6. 出图

```bash
python3 多时间步/ai_accelerator/plot_results.py
```

产出 `final_360_days_result.png`

### 7. 重训网络（只有换了 channels_list.txt 才做）

```bash
cd 多时间步/ai_accelerator
python3 generate_dataset.py
python3 train_bp.py
cd ../..
```

产出 `dataset.csv`、`weights.npz`

---

## 五、结果在哪看

不跑也能看，都在 `DONJON/SOMESTUFFS/Material/`：

- `BP/final_360_days_result.png` — 360 天最终图
- `BP/optimization_history_closedloop.csv` — 180 步结果
- `pso与ga的对比/Three_Algorithms_Comparison.png` — 三方对比图
- `多时间步/daily_optimization_30days.png` — 30 天多步图

---

## 六、报错怎么办

- 找不到 `channels_list.txt`：把它拷到当前目录
- 找不到 `./rdonjon`：你现在不在 `~/Version5_evn/Donjon` 里
- `ModuleNotFoundError: dd_evaluator`：把 `generate_dataset.py` 第 6 行改成 `from auto_run import evaluate`
- 图里中文是方框：把 `plot_results.py` 里的 `SimHei` 改成 `Noto Sans CJK SC`
- 想停：`Ctrl+C`

---

## 七、目录

```
换料闭环/          本轮主结果：180 步闭环（v11~v17）+ 图 + 证据 + 复现指南
状态续算/          燃耗场导出/写回，"从第 n 步重算"从 15 分钟变 5 秒
禁忌搜索/          上一阶段：禁忌搜索对照
自动化/            单步：DONJON 驱动、PSO、GA、通道提取
多时间步/
  Continuous_360/  多步串联（纯 DONJON）
  ai_accelerator/  旧 BP 代理 + 闭环（第 8 阶段结果）
DBO/               蜣螂算法对照
SOMESTUFFS/        每个阶段的记录与原始数据
项目总览.md        结论、现状、还没做的事
check_env.py       环境检查
```

---

## 八、本轮：换料闭环（v11~v17，主结果在这里）

前面七节都是历史阶段。**本轮做的是"180 步逐步闭环"**：每 2 天换 4 个通道 × ±8 组件，
硬约束 PPF ≤ 1.40，每一步的判定都由 DONJON 真算给出，不靠任何模型拍板。

不依赖 `多时间步/`，也不依赖 `BP` 权重。把这三个文件拷到 Donjon 根目录即可：

```bash
cd ~/Version5_evn/Donjon
cp $REPO/换料闭环/ai_loop17.py .
cp $REPO/换料闭环/plot_v17.py .
cp $REPO/换料闭环/channel_geom.json .
```

跑一条 180 步（约 65 分钟）：

```bash
python3 -u ai_loop17.py 180 3 4 1.400 1.400 1 1.385 7 6
```

`-u` 建议加，能实时看到每步的 Keff / PPF。最后那个数字是随机种子，
换成 0~7 就得到 8 条不同路线。

出图（Windows 上装了 matplotlib 也行）：

```bash
python plot_v17.py
```

**结果**（详见 [`换料闭环/多起点.md`](./换料闭环/多起点.md)）：

- 8 条独立种子，**5 条 180 步全程 0 超线**，3 条各 1~2 步微超（最大 1.4102）
- 主结果取 s6：PPF 均 1.3640 / 峰 1.3994，Keff 0.9968243 → 1.0035390
- 同种子重跑（s0）与 v16 逐字段一致 → 结果可复现

从零复现、要什么环境、怎么核对每条结论，看
[`换料闭环/复现指南.md`](./换料闭环/复现指南.md) 和 [`换料闭环/证据表.md`](./换料闭环/证据表.md)。
