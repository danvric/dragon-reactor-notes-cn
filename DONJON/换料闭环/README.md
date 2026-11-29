# 换料闭环（v11–v16）

逐步滚动的闭环换料程序：每步在候选池里挑动作，**判定完全由 DONJON 真算给出**。每步 2 天，180 步 = 360 天，每步换 4 个通道 × ±8 组件；硬约束 **PPF ≤ 1.40**，目标 **Keff 尽可能高**；初始态即官方 Candu6 算例。

> **代理的实际成色（`proxy_check.py` 实测，20 状态 40 动作）**：Keff 通道可用（相关 0.84、同状态排序正确 85%、去偏后相对误差中位 8e-5）；**PPF 通道失效**（相关 0.19、排序正确 50%，预测挤在 1.22~1.34、真值散在 1.29~1.45）。所以 PPF 这一项**没有任何代理参与判定**，全部靠真算。180 步的每个 Keff/PPF 都是 DONJON 输出，代理准不准都不改变结果。

**从零复现请看 [`复现指南.md`](./复现指南.md)，每条结论怎么复核请看 [`证据表.md`](./证据表.md)。**

---

## 目录

### 主程序与结果

| 文件 | 说明 |
| --- | --- |
| `ai_loop16.py` | **v16 主程序**：固定 k=4 + 选道搜索（180 步 0 超线），330 行 |
| `ai_loop17.py` | v16 + `SEED` 参数（多起点用；`SEED=0` 等价于 v16） |
| `跑8条.py` | 批量跑 8 条种子，已完成的自动跳过 |
| `对比8条.py` | 8 条出对比表，挑最稳的一条 |
| `ai_loop16_v16.csv` | 最终 180 步序列：每步通道、方向、Keff、PPF、候选真算值 |
| `states_v16.npz` | 每步燃耗场快照（4560 值 × 180 步，float32，约 3 MB） |
| `plot_loops.py` | 出图脚本（150 dpi，看结果用），产物见下节 |
| `plot_paper.py` | **出版级图**：300 dpi、中文字体、16 cm 宽，出 4 图 1 表 |
| `fig1_flow.py` | **图 1**：闭环流程框图（出版级），不读数据 |
| `channel_geom.json` | 380 通道的 22×22 栅格坐标与邻接表 |

### `多起点/` —— 8 条独立种子的对照（v17）

同规则、同初始态、只换随机种子跑 8 条。**5 条全程 0 超线**，3 条各 1~2 步微超（峰 1.4102）。
主结果取 **s6**（峰 1.3994）。另：`s0` 与 v16 逐字段一致，是「同种子重跑可复现」的证据。
结论与表见 [`多起点.md`](./多起点.md)，图见 `图/fig5_multistart.png`。

### `图/` —— 本轮结果图（论文可直接用）

| 文件 | 内容 | 高清图注建议 |
| --- | --- | --- |
| `fig1_keff.png` | Keff vs 天数，11 个方案叠画，图例带起止值 | "图 X　各换料策略的 k_eff 随时间变化（180 步 / 360 天）" |
| `fig2_ppf.png` | PPF vs 天数，1.40 虚线，违规点标红叉 | "图 Y　各策略的功率峰因子；红叉为越过 1.40 的步；v16 无红叉" |
| `fig3_ppf_hist.png` | PPF 分布直方图，1.40 竖线 | "图 Z　PPF 分布；v16 整体左移且右尾不越线" |
| `fig4_lattice.png` | 堆芯布置：左=180 步里各通道被换次数，右=某一步 4 通道与方向（红 +8 / 蓝 −8） | "图 W　CANDU-6 通道布置与换料分布" |
| `fig_proxy.png` | 代理预测 vs DONJON 真算散点，标题带 MAE | "图 V　代理模型精度" |
| `summary.txt` | 11 个方案的数值汇总表 | "表 X　各换料策略结果对比" |
| `table.md` | 同一张表的 Markdown 版，含第 8 阶段旧闭环对照 | 直接粘进论文 |
| `CANDU堆AI换料优化项目交接评估.png` | 项目整体交接评估图 | 汇报用，不进论文 |

**出图命令与产物位置**：

```bash
cd /mnt/e/Programming/Ubuntu22/Version5.0/Donjon   # 必须在能读到 ai_loop*.csv 的目录
python3 plot_loops.py
```

`plot_loops.py` 把所有图**写在当前目录**（默认 `.`），不会自己建子目录。三个出图脚本各管一部分：

| 脚本 | 产出 | 耗时 |
| --- | --- | --- |
| `plot_loops.py` | `fig1_keff.png`、`fig2_ppf.png`、`fig3_ppf_hist.png`、`summary.txt`、`table.md` | 10 秒，纯读 CSV |
| `lattice_plot.py` | `fig4_lattice.png` | 5 秒，纯读 CSV + 几何 |
| `proxy_check.py` | `proxy_check.csv`、`fig_proxy.png` | **约 5 分钟**，要真算 |

跑完统一归位：

```bash
mkdir -p 换料闭环/图 && mv fig*.png summary.txt table.md 换料闭环/图/
```

`plot_loops.py` 除了 `ai_loop*.csv`，还会自动找 `optimization_history_closedloop.csv`（第 8 阶段旧闭环）一起画——这样"5 步超线 → 0 步"在同一张图上能看见。找不到就静默跳过。

图里按文件名认方案（映射表在 `plot_loops.py` 第 20~31 行 `LABEL`）。**新增版本要在 `LABEL` 里加一行，否则图例会显示原始文件名。**

### `探针/` —— 单点真算的小工具（每次 6 秒）

| 文件 | 干什么 |
| --- | --- |
| `probe_next.py` | 官方算例复现 + 同状态不同 k 的对照 |
| `probe_zero.py` | 同一状态测 k=0~4，看"换几根"的边际效果 |
| `probe_min.py` | 同一状态测 10 种 4 通道组合，找出"换哪 4 个"的杠杆（本轮关键实验） |
| `map_channels.py` | 从 `channels_list.txt` 重建 22×22 栅格图 |
| `probe_dir.py` / `probe_multi.py` / `probe_state.py` / `probe_wb.py` | 早期探针：方向、多动作、状态读写、燃耗场读写 |

### `工具/` —— 辅助脚本

`baseline30.py`（基线）、`collect_data.py` / `dump_state.py` / `dump2.py`（数据抓取与导出）、`parse_dump.py`（解析 `.result`）、`replay_csv.py`（按 CSV 重放序列）、`scan_k.py`（扫 k）、`verify_restart.py`（续算等价性校验）、`check_bug.py`、`loop5.py`、`tidy.py`、`publish.py`。

### `记录/`、`官方算例/`、`存档/`

- `记录/`：`step1_burnup.txt`、`step1_bundpw.txt`（第一次接通燃耗写回时抓的数）、`probe_state_dump.txt`
- `官方算例/Candu6.txt`：官方 deck 全文（换料段在第 72~80 行，Keff 断言在第 155~156 行）
- `存档/`：v1~v15 的代码与结果，含失败版 v14 / v15（**负对照，别删**）

---

## 跑之前

1. DONJON 5 已编译，当前目录下有 `./rdonjon`
2. 当前目录有 `channels_list.txt`（380 行）
3. 第一次运行会自动把 `data/Candu6_proc/SetBurnup.c2m` 备份成 `SetBurnup_orig.c2m`
4. 每跑一步都会覆盖 `data/Candu6.x2m` 和根目录 `Candu6.x2m`，**别和别的实验同时跑**

## 复现最终结果

```bash
cd /mnt/e/Programming/Ubuntu22/Version5.0/Donjon
python3 -u ai_loop16.py 180 3 4 1.400 1.400 1 1.385 7
```

参数：`步数 / 常态真算数 / k / 合格线 / 硬线 / 起始步 / 扩算阈值 / 扩算上限`

约 60~75 分钟（约 570 次真算）。产物：`ai_loop16_v16.csv`、`states_v16/`（每步 `sNNN.npy`）、`states_v16.npz`。

想换一条路线（多起点）：

```bash
python3 -u ai_loop17.py 180 3 4 1.400 1.400 1 1.385 7 6   # 最后一位是 SEED，0~7
```

产物改叫 `ai_loop17_s6.csv`、`states_v17_s6.npz`，不覆盖 v16。

## 从任意一步续跑（状态续算）

```bash
python3 -u ai_loop16.py 180 3 4 1.400 1.400 122 1.385 7
```

从第 122 步起，状态取 `states_v16/s121.npy`；若该目录没有，会回退读 `states_v13.npz` 的 `s121`。

**复核等价性**：随便挑一步 n，用上面的续跑方式从 s(n−1) 只跑 1 步，与 CSV 第 n 行的 Keff / PPF 对比，应当逐位一致（已用官方算例和第 29 步两次硬证明过，见 `../SOMESTUFFS/状态续算与历史重算.md`）。

## CSV 列

`Step, Day, k, PrevK, Real_Keff, Real_PPF, Dis_topk, Dis_cand, Ladder, Channels, Dirs, Cands`

- `Cands` 是该步所有真算候选的 PPF（选中的那个也在里面），可用来复核"为什么选了这一个"
- `Ladder` = `k4` 表示常态 3 个候选，`k4x7` 表示扩算到 7 个

## 归档

```bash
cd /mnt/e/Programming/Ubuntu22/Version5.0/Donjon
cp /你的仓库路径/DONJON/换料闭环/归档到仓库.py .
python3 归档到仓库.py "/你的仓库路径"           # 按清单复制 + 提交
```

它把 Donjon 根目录下该进仓库的文件按清单复制到 `换料闭环/` 各子目录（`图/`、`探针/`、`工具/`、`存档/`、`记录/`、`官方算例/`），只复制不删源；认不出的文件不动，在 `归档报告.txt` 里列给你。
