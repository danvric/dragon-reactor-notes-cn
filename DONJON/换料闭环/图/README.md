# 图/

本轮的正式结果图。由 `../plot_loops.py` 生成，命令：

```bash
cd /你的路径/Donjon
python3 ../换料闭环/plot_loops.py .        # 或在根目录：python3 plot_loops.py
```

脚本把四件产物写在**当前目录**，跑完手动放进这里：

```bash
mv fig1_keff.png fig2_ppf.png fig3_ppf_hist.png fig4_lattice.png fig_proxy.png fig5_multistart.png summary.txt table.md 换料闭环/图/
```

| 文件 | 内容 | 论文图注建议 |
| --- | --- | --- |
| `fig1_keff.png` | Keff vs 天数（180 步 = 360 天），11 个方案叠画，图例带起止值 | 各换料策略的 k_eff 随时间变化 |
| `fig2_ppf.png` | PPF vs 天数，1.40 虚线，违规点红叉 | 功率峰因子；红叉为越过 1.40 的步；v16 无红叉 |
| `fig3_ppf_hist.png` | PPF 分布直方图，1.40 竖线 | PPF 分布；v16 整体左移且右尾不越线 |
| `fig4_lattice.png` | `../lattice_plot.py` 出：左=各通道被换次数，右=指定步 4 通道与方向 | CANDU-6 通道布置与换料分布 |
| `fig5_multistart.png` | `../plot_v17.py` 出：8 条种子的 PPF 与 Keff 叠画，越线的点标红 | 多起点稳健性：5/8 全程 0 超线 |
| `fig_proxy.png` | `../plot_proxy.py` 出：代理 vs 真算散点（只读 `../proxy_check.csv`） | 代理模型精度：Keff 可用、PPF 失效 |
| `summary.txt` | 11 个方案数值汇总（步数、起止 Keff、每步漂移、PPF 均值/峰、违规数），纯文本可直接粘进论文表格 | 各策略结果对比表 |

图里只读 `ai_loop*.csv`，按文件名认方案（映射见 `plot_loops.py` 第 20~31 行 `LABEL`）。只跑过 v16 的话，图上只有一条线，这是正常的。

`CANDU堆AI换料优化项目交接评估.png` 也放这里——汇报用，不进论文。
