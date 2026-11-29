#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
归档到仓库.py —— 放在 Donjon 根目录，跑一次，自动整理 + 进仓库 + 提交 + 推送。

用法（在 Donjon 根目录，即能看到 rdonjon / data/ 的那一层）：

    python3 归档到仓库.py                    # 自动找仓库
    python3 归档到仓库.py /仓库的DONJON路径    # 仓库不在这附近时手动指定
    python3 归档到仓库.py --dry              # 只看会做什么，不动文件

它做的事：
  1. 把该进仓库的文件复制到 仓库/DONJON/换料闭环/ 下的各子目录（源文件不动、不删）
  2. 写 .gitignore（DONJON 本体、日志、废快照排除；v16/v13/m0 的 npz 保留）
  3. git add -A + commit
  4. 尝试 git push；没权限就只 commit，把 push 命令打给你

安全：全程只新增/更新仓库里的文件，不删除任何东西；搞错了 git reset 就能退回。
"""

import os
import re
import shutil
import subprocess
import sys

REMOTE_KEY = "dragon-reactor-notes-cn"

# ------------------------------------------------------------------ 分类清单
# 目标子目录（相对 仓库/DONJON/）
MAP = {}

def put(files, sub):
    for f in files:
        MAP[f] = sub

put(["ai_loop16.py", "ai_loop16_v16.csv", "states_v16.npz",
     "plot_loops.py", "lattice_plot.py", "proxy_check.py", "plot_proxy.py",
     "plot_paper.py", "fig1_flow.py",
     "proxy_check.csv",
     "channel_geom.json", "交接核对.py", "归档到仓库.py"], "换料闭环")

put(["ai_loop17.py", "跑8条.py", "对比8条.py", "plot_v17.py"], "换料闭环")

put(["ai_loop17_s0.csv", "ai_loop17_s1.csv", "ai_loop17_s2.csv", "ai_loop17_s3.csv",
     "ai_loop17_s4.csv", "ai_loop17_s5.csv", "ai_loop17_s6.csv", "ai_loop17_s7.csv",
     "对比8条.md"], "换料闭环/多起点")

put(["fig1_flow.png"], "换料闭环/图")

put(["fig1_keff.png", "fig2_ppf.png", "fig3_ppf_hist.png",
     "fig4_lattice.png", "fig_proxy.png", "fig5_multistart.png",
     "summary.txt", "table.md",
     "CANDU堆AI换料优化项目交接评估.png"], "换料闭环/图")

put(["probe_next.py", "probe_zero.py", "probe_min.py", "map_channels.py",
     "probe_dir.py", "probe_multi.py", "probe_state.py", "probe_wb.py"],
    "换料闭环/探针")

# states_m0 / states_v13 必须进：三个探针脚本靠它们跳状态，缺了跑不动
put(["states_v13.npz", "states_m0.npz", "honest_greedy_baseline.csv",
     "honest_traj.jsonl", "traj4.csv"], "换料闭环/存档")

put(["baseline30.py", "collect_data.py", "dump2.py", "dump_state.py",
     "parse_dump.py", "replay_csv.py", "scan_k.py", "tidy.py",
     "verify_restart.py", "check_bug.py", "loop5.py", "publish.py",
     "auto_run.py"], "换料闭环/工具")

put(["step1_burnup.txt", "step1_bundpw.txt", "probe_state_dump.txt"],
    "换料闭环/记录")

put(["Candu6.txt"], "换料闭环/官方算例")

# 不进仓库的，附理由
SKIP = {
    "bin": "DONJON 本体", "lib": "DONJON 本体", "src": "DONJON 本体",
    "Makefile": "DONJON 本体", "Linux_x86_64": "本体编译产物",
    "data": "本体数据", "rdonjon": "本体启动脚本",
    "Candu6.x2m": "每步被覆盖的输入",
    "SetBurnup_orig.c2m": "本体件", "SetBurnup_step1.c2m": "本体件",
    "__pycache__": "Python 缓存", "logs": "运行日志",
    "run14.log": "日志", "ai11_180.log": "日志",
    "states.npz": "早期快照，已被 v16 取代",
    "states_m2_t030.npz": "早期快照",
    "states_v14": "失败版", "states_v14.npz": "失败版",
    "states_v15": "失败版", "states_v15.npz": "失败版",
    "states_v16": "逐步 npy，npz 已含",
    "weights.npz": "仓库 Material/BP/ 已有",
    "samples.csv": "疑似等同 Material/BP/dataset.csv",
    "probe_burnup.npy": "探针临时产物",
    ".repo_path": "脚本自己的记忆文件",
    "归档报告.txt": "脚本输出",
}

LOG_RE = re.compile(r"^(cd_s\d\d_c\d\.log|.*\.result|.*\.o|.*\.a)$")

GITIGNORE = """# DONJON 本体（需自行安装，不进仓库）
bin/
lib/
src/
Makefile
Linux_x86_64/
data/
rdonjon
Candu6.x2m
SetBurnup_orig.c2m
SetBurnup_step1.c2m

# 运行产物
*.result
*.o
*.a
__pycache__/

# 日志
logs/
cd_s*.log
ai11_180.log
run14.log
probe_state_dump.txt

# 失败版快照（负对照结论已写进 SOMESTUFFS，文件本身不必入库）
states_v14/
states_v14.npz
states_v15/
states_v15.npz
states_v16/

states_v17_s*/

# 有意保留：states_v16.npz / states_v13.npz / states_m0.npz
"""


# ------------------------------------------------------------------ 随包文档
# 内嵌文档：目标不存在就写；内容不同就覆盖（这些文档由本脚本维护）。
DOCS = [
    ('README.md', '先看这里', '# CANDU-6 连续换料优化 · 操作手册\n\n用 DONJON 做 CANDU-6 长周期连续换料优化。下面按顺序做，一步一条命令。\n\n> **先看这里（30 秒选路线）**\n>\n> - 想要结论、现在做到哪一步 → [`项目总览.md`](./项目总览.md)\n> - 想从头复现本轮结果 → [`换料闭环/复现指南.md`](./换料闭环/复现指南.md)\n> - 想知道每条结论凭什么 → [`换料闭环/证据表.md`](./换料闭环/证据表.md)\n> - 想看每个阶段干了什么 → [`SOMESTUFFS/README.md`](./SOMESTUFFS/README.md)\n> - 只想照着敲命令 → 往下看本文档\n>\n> 本文档一~七节是**前 8 个阶段**（单周期 PSO/GA/DBO、多步串联、旧 BP 闭环）；\n> **本轮 v11~v17 的最新结果在 `换料闭环/`，直接看第八节。**\n\n\n---\n\n## 一、先确认这三样在\n\n- DONJON 5 装好，`~/Version5_evn/Donjon/` 里有 `rdonjon`\n- 官方算例在：`data/Candu6.x2m`\n- Python 3 装好\n\n装 Python 库：\n\n```bash\npython3 -m pip install numpy pandas matplotlib\n```\n\n---\n\n## 二、放文件（只做一次）\n\n把第一行的路径换成你自己的仓库路径，然后整段粘贴：\n\n```bash\ncd ~/Version5_evn/Donjon\nREPO=/你的仓库路径/DONJON\ncp -r $REPO/自动化 .\ncp -r $REPO/DBO .\ncp -r $REPO/多时间步 .\ncp $REPO/channels_list.txt .\ncp $REPO/check_env.py .\ncp $REPO/requirements.txt .\ncp $REPO/SOMESTUFFS/Material/BP/dataset.csv 多时间步/ai_accelerator/\ncp $REPO/SOMESTUFFS/Material/BP/weights.npz 多时间步/ai_accelerator/\ncp data/Candu6.x2m data/Candu6.x2m.bak\n```\n\n仓库里没有 `channels_list.txt` 时，上面那条换成：\n\n```bash\npython3 自动化/extract_from_c2m.py\n```\n\n**每开一个新终端，先执行这一行：**\n\n```bash\nexport PYTHONPATH=$PWD/自动化:$PWD/多时间步/ai_accelerator:$PWD/多时间步/Continuous_360\n```\n\n---\n\n## 三、检查能不能跑\n\n```bash\npython3 check_env.py\n```\n\n全绿就往下走；有红字照红字做。\n\n```bash\npython3 -c "from auto_run import evaluate; print(evaluate([\'U11\',\'R20\',\'P06\',\'K07\']))"\n```\n\n打印出 `(0.9961516, 1.2999, ...)` 就是通了，约 4 秒。\n\n---\n\n## 四、跑实验\n\n都在 `~/Version5_evn/Donjon` 下执行。想跑哪个跑哪个。\n\n### 1. 单步 PSO（约 25 分钟）\n\n```bash\npython3 自动化/pso_optimizer.py\n```\n\n产出 `pso_history.csv`\n\n### 2. 单步 GA（约 25 分钟）\n\n```bash\npython3 自动化/ga_optimizer.py\n```\n\n产出 `ga_history.csv`\n\n### 3. 单步 DBO（约 25 分钟）\n\n```bash\npython3 DBO/dbo_optimizer.py\n```\n\n产出 `dbo_history.csv`\n\n### 4. 30 天多步模拟（约 8 分钟）\n\n```bash\npython3 多时间步/Continuous_360/main_360_pso.py\n```\n\n产出 `daily_optimization_history.csv`\n\n### 5. 360 天主结果（约 20 分钟）\n\n```bash\npython3 多时间步/ai_accelerator/main_360_pso.py\n```\n\n产出 `optimization_history_closedloop.csv`\n\n### 6. 出图\n\n```bash\npython3 多时间步/ai_accelerator/plot_results.py\n```\n\n产出 `final_360_days_result.png`\n\n### 7. 重训网络（只有换了 channels_list.txt 才做）\n\n```bash\ncd 多时间步/ai_accelerator\npython3 generate_dataset.py\npython3 train_bp.py\ncd ../..\n```\n\n产出 `dataset.csv`、`weights.npz`\n\n---\n\n## 五、结果在哪看\n\n不跑也能看，都在 `DONJON/SOMESTUFFS/Material/`：\n\n- `BP/final_360_days_result.png` — 360 天最终图\n- `BP/optimization_history_closedloop.csv` — 180 步结果\n- `pso与ga的对比/Three_Algorithms_Comparison.png` — 三方对比图\n- `多时间步/daily_optimization_30days.png` — 30 天多步图\n\n---\n\n## 六、报错怎么办\n\n- 找不到 `channels_list.txt`：把它拷到当前目录\n- 找不到 `./rdonjon`：你现在不在 `~/Version5_evn/Donjon` 里\n- `ModuleNotFoundError: dd_evaluator`：把 `generate_dataset.py` 第 6 行改成 `from auto_run import evaluate`\n- 图里中文是方框：把 `plot_results.py` 里的 `SimHei` 改成 `Noto Sans CJK SC`\n- 想停：`Ctrl+C`\n\n---\n\n## 七、目录\n\n```\n换料闭环/          本轮主结果：180 步闭环（v11~v17）+ 图 + 证据 + 复现指南\n状态续算/          燃耗场导出/写回，"从第 n 步重算"从 15 分钟变 5 秒\n禁忌搜索/          上一阶段：禁忌搜索对照\n自动化/            单步：DONJON 驱动、PSO、GA、通道提取\n多时间步/\n  Continuous_360/  多步串联（纯 DONJON）\n  ai_accelerator/  旧 BP 代理 + 闭环（第 8 阶段结果）\nDBO/               蜣螂算法对照\nSOMESTUFFS/        每个阶段的记录与原始数据\n项目总览.md        结论、现状、还没做的事\ncheck_env.py       环境检查\n```\n\n---\n\n## 八、本轮：换料闭环（v11~v17，主结果在这里）\n\n前面七节都是历史阶段。**本轮做的是"180 步逐步闭环"**：每 2 天换 4 个通道 × ±8 组件，\n硬约束 PPF ≤ 1.40，每一步的判定都由 DONJON 真算给出，不靠任何模型拍板。\n\n不依赖 `多时间步/`，也不依赖 `BP` 权重。把这三个文件拷到 Donjon 根目录即可：\n\n```bash\ncd ~/Version5_evn/Donjon\ncp $REPO/换料闭环/ai_loop17.py .\ncp $REPO/换料闭环/plot_v17.py .\ncp $REPO/换料闭环/channel_geom.json .\n```\n\n跑一条 180 步（约 65 分钟）：\n\n```bash\npython3 -u ai_loop17.py 180 3 4 1.400 1.400 1 1.385 7 6\n```\n\n`-u` 建议加，能实时看到每步的 Keff / PPF。最后那个数字是随机种子，\n换成 0~7 就得到 8 条不同路线。\n\n出图（Windows 上装了 matplotlib 也行）：\n\n```bash\npython plot_v17.py\n```\n\n**结果**（详见 [`换料闭环/多起点.md`](./换料闭环/多起点.md)）：\n\n- 8 条独立种子，**5 条 180 步全程 0 超线**，3 条各 1~2 步微超（最大 1.4102）\n- 主结果取 s6：PPF 均 1.3640 / 峰 1.3994，Keff 0.9968243 → 1.0035390\n- 同种子重跑（s0）与 v16 逐字段一致 → 结果可复现\n\n从零复现、要什么环境、怎么核对每条结论，看\n[`换料闭环/复现指南.md`](./换料闭环/复现指南.md) 和 [`换料闭环/证据表.md`](./换料闭环/证据表.md)。\n'),
    ('换料闭环/README.md', '复现指南.md', '# 换料闭环（v11–v16）\n\n逐步滚动的闭环换料程序：每步在候选池里挑动作，**判定完全由 DONJON 真算给出**。每步 2 天，180 步 = 360 天，每步换 4 个通道 × ±8 组件；硬约束 **PPF ≤ 1.40**，目标 **Keff 尽可能高**；初始态即官方 Candu6 算例。\n\n> **代理的实际成色（`proxy_check.py` 实测，20 状态 40 动作）**：Keff 通道可用（相关 0.84、同状态排序正确 85%、去偏后相对误差中位 8e-5）；**PPF 通道失效**（相关 0.19、排序正确 50%，预测挤在 1.22~1.34、真值散在 1.29~1.45）。所以 PPF 这一项**没有任何代理参与判定**，全部靠真算。180 步的每个 Keff/PPF 都是 DONJON 输出，代理准不准都不改变结果。\n\n**从零复现请看 [`复现指南.md`](./复现指南.md)，每条结论怎么复核请看 [`证据表.md`](./证据表.md)。**\n\n---\n\n## 目录\n\n### 主程序与结果\n\n| 文件 | 说明 |\n| --- | --- |\n| `ai_loop16.py` | **v16 主程序**：固定 k=4 + 选道搜索（180 步 0 超线），330 行 |\n| `ai_loop17.py` | v16 + `SEED` 参数（多起点用；`SEED=0` 等价于 v16） |\n| `跑8条.py` | 批量跑 8 条种子，已完成的自动跳过 |\n| `对比8条.py` | 8 条出对比表，挑最稳的一条 |\n| `ai_loop16_v16.csv` | 最终 180 步序列：每步通道、方向、Keff、PPF、候选真算值 |\n| `states_v16.npz` | 每步燃耗场快照（4560 值 × 180 步，float32，约 3 MB） |\n| `plot_loops.py` | 出图脚本（150 dpi，看结果用），产物见下节 |\n| `plot_paper.py` | **出版级图**：300 dpi、中文字体、16 cm 宽，出 4 图 1 表 |\n| `fig1_flow.py` | **图 1**：闭环流程框图（出版级），不读数据 |\n| `channel_geom.json` | 380 通道的 22×22 栅格坐标与邻接表 |\n\n### `多起点/` —— 8 条独立种子的对照（v17）\n\n同规则、同初始态、只换随机种子跑 8 条。**5 条全程 0 超线**，3 条各 1~2 步微超（峰 1.4102）。\n主结果取 **s6**（峰 1.3994）。另：`s0` 与 v16 逐字段一致，是「同种子重跑可复现」的证据。\n结论与表见 [`多起点.md`](./多起点.md)，图见 `图/fig5_multistart.png`。\n\n### `图/` —— 本轮结果图（论文可直接用）\n\n| 文件 | 内容 | 高清图注建议 |\n| --- | --- | --- |\n| `fig1_keff.png` | Keff vs 天数，11 个方案叠画，图例带起止值 | "图 X\u3000各换料策略的 k_eff 随时间变化（180 步 / 360 天）" |\n| `fig2_ppf.png` | PPF vs 天数，1.40 虚线，违规点标红叉 | "图 Y\u3000各策略的功率峰因子；红叉为越过 1.40 的步；v16 无红叉" |\n| `fig3_ppf_hist.png` | PPF 分布直方图，1.40 竖线 | "图 Z\u3000PPF 分布；v16 整体左移且右尾不越线" |\n| `fig4_lattice.png` | 堆芯布置：左=180 步里各通道被换次数，右=某一步 4 通道与方向（红 +8 / 蓝 −8） | "图 W\u3000CANDU-6 通道布置与换料分布" |\n| `fig_proxy.png` | 代理预测 vs DONJON 真算散点，标题带 MAE | "图 V\u3000代理模型精度" |\n| `summary.txt` | 11 个方案的数值汇总表 | "表 X\u3000各换料策略结果对比" |\n| `table.md` | 同一张表的 Markdown 版，含第 8 阶段旧闭环对照 | 直接粘进论文 |\n| `CANDU堆AI换料优化项目交接评估.png` | 项目整体交接评估图 | 汇报用，不进论文 |\n\n**出图命令与产物位置**：\n\n```bash\ncd /mnt/e/Programming/Ubuntu22/Version5.0/Donjon   # 必须在能读到 ai_loop*.csv 的目录\npython3 plot_loops.py\n```\n\n`plot_loops.py` 把所有图**写在当前目录**（默认 `.`），不会自己建子目录。三个出图脚本各管一部分：\n\n| 脚本 | 产出 | 耗时 |\n| --- | --- | --- |\n| `plot_loops.py` | `fig1_keff.png`、`fig2_ppf.png`、`fig3_ppf_hist.png`、`summary.txt`、`table.md` | 10 秒，纯读 CSV |\n| `lattice_plot.py` | `fig4_lattice.png` | 5 秒，纯读 CSV + 几何 |\n| `proxy_check.py` | `proxy_check.csv`、`fig_proxy.png` | **约 5 分钟**，要真算 |\n\n跑完统一归位：\n\n```bash\nmkdir -p 换料闭环/图 && mv fig*.png summary.txt table.md 换料闭环/图/\n```\n\n`plot_loops.py` 除了 `ai_loop*.csv`，还会自动找 `optimization_history_closedloop.csv`（第 8 阶段旧闭环）一起画——这样"5 步超线 → 0 步"在同一张图上能看见。找不到就静默跳过。\n\n图里按文件名认方案（映射表在 `plot_loops.py` 第 20~31 行 `LABEL`）。**新增版本要在 `LABEL` 里加一行，否则图例会显示原始文件名。**\n\n### `探针/` —— 单点真算的小工具（每次 6 秒）\n\n| 文件 | 干什么 |\n| --- | --- |\n| `probe_next.py` | 官方算例复现 + 同状态不同 k 的对照 |\n| `probe_zero.py` | 同一状态测 k=0~4，看"换几根"的边际效果 |\n| `probe_min.py` | 同一状态测 10 种 4 通道组合，找出"换哪 4 个"的杠杆（本轮关键实验） |\n| `map_channels.py` | 从 `channels_list.txt` 重建 22×22 栅格图 |\n| `probe_dir.py` / `probe_multi.py` / `probe_state.py` / `probe_wb.py` | 早期探针：方向、多动作、状态读写、燃耗场读写 |\n\n### `工具/` —— 辅助脚本\n\n`baseline30.py`（基线）、`collect_data.py` / `dump_state.py` / `dump2.py`（数据抓取与导出）、`parse_dump.py`（解析 `.result`）、`replay_csv.py`（按 CSV 重放序列）、`scan_k.py`（扫 k）、`verify_restart.py`（续算等价性校验）、`check_bug.py`、`loop5.py`、`tidy.py`、`publish.py`。\n\n### `记录/`、`官方算例/`、`存档/`\n\n- `记录/`：`step1_burnup.txt`、`step1_bundpw.txt`（第一次接通燃耗写回时抓的数）、`probe_state_dump.txt`\n- `官方算例/Candu6.txt`：官方 deck 全文（换料段在第 72~80 行，Keff 断言在第 155~156 行）\n- `存档/`：v1~v15 的代码与结果，含失败版 v14 / v15（**负对照，别删**）\n\n---\n\n## 跑之前\n\n1. DONJON 5 已编译，当前目录下有 `./rdonjon`\n2. 当前目录有 `channels_list.txt`（380 行）\n3. 第一次运行会自动把 `data/Candu6_proc/SetBurnup.c2m` 备份成 `SetBurnup_orig.c2m`\n4. 每跑一步都会覆盖 `data/Candu6.x2m` 和根目录 `Candu6.x2m`，**别和别的实验同时跑**\n\n## 复现最终结果\n\n```bash\ncd /mnt/e/Programming/Ubuntu22/Version5.0/Donjon\npython3 -u ai_loop16.py 180 3 4 1.400 1.400 1 1.385 7\n```\n\n参数：`步数 / 常态真算数 / k / 合格线 / 硬线 / 起始步 / 扩算阈值 / 扩算上限`\n\n约 60~75 分钟（约 570 次真算）。产物：`ai_loop16_v16.csv`、`states_v16/`（每步 `sNNN.npy`）、`states_v16.npz`。\n\n想换一条路线（多起点）：\n\n```bash\npython3 -u ai_loop17.py 180 3 4 1.400 1.400 1 1.385 7 6   # 最后一位是 SEED，0~7\n```\n\n产物改叫 `ai_loop17_s6.csv`、`states_v17_s6.npz`，不覆盖 v16。\n\n## 从任意一步续跑（状态续算）\n\n```bash\npython3 -u ai_loop16.py 180 3 4 1.400 1.400 122 1.385 7\n```\n\n从第 122 步起，状态取 `states_v16/s121.npy`；若该目录没有，会回退读 `states_v13.npz` 的 `s121`。\n\n**复核等价性**：随便挑一步 n，用上面的续跑方式从 s(n−1) 只跑 1 步，与 CSV 第 n 行的 Keff / PPF 对比，应当逐位一致（已用官方算例和第 29 步两次硬证明过，见 `../SOMESTUFFS/状态续算与历史重算.md`）。\n\n## CSV 列\n\n`Step, Day, k, PrevK, Real_Keff, Real_PPF, Dis_topk, Dis_cand, Ladder, Channels, Dirs, Cands`\n\n- `Cands` 是该步所有真算候选的 PPF（选中的那个也在里面），可用来复核"为什么选了这一个"\n- `Ladder` = `k4` 表示常态 3 个候选，`k4x7` 表示扩算到 7 个\n\n## 归档\n\n```bash\ncd /mnt/e/Programming/Ubuntu22/Version5.0/Donjon\ncp /你的仓库路径/DONJON/换料闭环/归档到仓库.py .\npython3 归档到仓库.py "/你的仓库路径"           # 按清单复制 + 提交\n```\n\n它把 Donjon 根目录下该进仓库的文件按清单复制到 `换料闭环/` 各子目录（`图/`、`探针/`、`工具/`、`存档/`、`记录/`、`官方算例/`），只复制不删源；认不出的文件不动，在 `归档报告.txt` 里列给你。\n'),
    ('换料闭环/复现指南.md', '第 0 步', '# 复现指南\n\n从一台干净的 Linux（WSL / Ubuntu 22.04 均可）到本轮的 0/180 超线结果，全程约 1.5 小时，其中绝大多数时间是第 4 步在跑。\n\n**这份指南只解决一件事：让你不用问作者，自己把数算出来，并和仓库里的 CSV 逐位对上。**\n\n---\n\n## 第 0 步\u3000前提：DONJON 5 本体不在这个仓库\n\n仓库里只有"怎么用 DONJON 做的代码和结果"，**不含** DONJON 本体。你需要自备一份能跑的 DONJON 5，目录里必须有：\n\n```\nDonjon/\n├── rdonjon                 ← 启动脚本，必须可执行\n├── Linux_x86_64/           ← 编译产物，跑完在这里出 Candu6.result\n├── data/\n│   ├── Candu6.x2m          ← 官方 CANDU-6 算例\n│   └── Candu6_proc/\n│       └── SetBurnup.c2m   ← 燃耗场输入，我们每步改写的就是它\n└── Makefile / src / bin / lib\n```\n\n缺失的（`rdonjon`、`Linux_x86_64`、`data`）请找课题组要，或者按 DONJON 官方安装说明自己编译。**这一步不通，后面全部不用试**——先解决它。\n\nPython 侧只要三个包：\n\n```bash\npython3 -m pip install numpy pandas matplotlib\n```\n\n`torch` 不需要（本轮代理是硬编码的 Ridge 线性回归，不是神经网络）。\n\n---\n\n## 第 1 步\u3000环境自检（10 秒）\n\n把仓库里的 `DONJON/` 内容放进你的 Donjon 根目录，然后在根目录执行：\n\n```bash\ncd /你的路径/Donjon\npython3 check_env.py\n```\n\n要看到的是全绿：Python ≥ 3.8、`rdonjon` 存在且可执行、`data/Candu6.x2m` 存在、`channels_list.txt` 有 380 行、numpy/pandas/matplotlib 齐全。\n\n想连"能不能真算"一起验：\n\n```bash\npython3 check_env.py --smoke\n```\n\n约 5~7 秒，会打印一次 Keff。**期望 0.9962499**（第 2 步会解释这个数为什么是这个数）。\n\n> 报 `找不到 ./rdonjon` = 你不在 Donjon 根目录。\n> 报 `channels_list.txt 不是 380 行` = 这份清单被改过，代理会跟着失真，换回原版。\n\n---\n\n## 第 2 步\u3000先把官方算例复现出来（约 40 秒，最关键的一步）\n\n这一步不验证我们的算法，只验证一件事：**这套代码读写燃耗场的方式，和 DONJON 原生的连续计算完全等价。**\n\n```bash\ncp 换料闭环/探针/probe_next.py .\ncp 换料闭环/存档/states_m0.npz .\npython3 -u probe_next.py\n```\n\n`probe_next.py` 会依次回答四个问题，**A 是最重要的**：\n\n| 项 | 期望值 | 含义 |\n| --- | --- | --- |\n| A. 官方算例 Keff | **0.9962499** | 与官方 deck 里写死的断言值差 **0.0e+00** |\n| A. 官方算例 PPF | **1.2692** | 官方序列（3.1 天烧深，Q12/O01/D15/M02 全 `+8`） |\n| D. 从 s28 快照重跑第 29 步 | Keff **1.0009260**、PPF **1.4289** | 与连续跑到底的结果**逐位一致** |\n\n**为什么这两条是复现的地基**：我们的闭环不是"每步开个新算例"，而是每步把 4560 束的 `BURN-INST` 全量导出、写回 `SetBurnup.c2m` 的 `INST-BVAL` 段。如果这个写回有任何偏差，后面 180 步全是错的。A 项差 0.0、D 项逐位一致，才说明"从任意一步重算"是可信的——这也是每步只真算 3~7 个候选（而不是重放 180 步）的前提。\n\n跑完自动还原 `SetBurnup.c2m`，不改你的任何状态文件。若想清理：`rm probe_next.py states_m0.npz`。\n\n---\n\n## 第 3 步\u3000冒烟：跑 1 步（约 8 秒）\n\n确认"代理筛候选 → 真算 3 个 → 选 1 个 → 写回"整条链路通：\n\n```bash\npython3 -u ai_loop16.py 1 3 4 1.400 1.400 1 1.385 7\n```\n\n期望：打印本步候选、选中通道与方向、Keff、PPF，生成 `ai_loop16_v16.csv`（1 行）和 `states_v16/s001.npy`。\n\n用 `SEED=0` 跑，这一步的 Keff/PPF 应当与仓库 CSV 第 1 行**完全一致**（种子由步号固定，见证据表 H1）。只有换 SEED 才会走另一条路线。\n\n---\n\n## 第 4 步\u3000全长 180 步（60~75 分钟）\n\n```bash\npython3 -u ai_loop16.py 180 3 4 1.400 1.400 1 1.385 7\n```\n\n参数含义：`步数 / 常态真算数 / k / 合格线 / 硬线 / 起始步 / 扩算阈值 / 扩算上限`。\n\n跑的过程中每步会打印一行，大约 20~25 秒一步。**别中途开第二个实例**——它们会同时覆盖 `data/Candu6.x2m`，结果会串（v14 就吃过这个亏，CSV 里出现了编号 115 行）。\n\n产物：\n\n| 文件 | 内容 |\n| --- | --- |\n| `ai_loop16_v16.csv` | 180 行，每步一行，含全部候选真算值 |\n| `states_v16/sNNN.npy` | 每步的 4560 维燃耗场（中间快照） |\n| `states_v16.npz` | 上面全部快照压成一个（约 2.9 MB） |\n\n---\n\n## 第 5 步\u3000对表：你的结果和仓库的结果差多少（2 分钟）\n\n```bash\npython3 换料闭环/交接核对.py\n```\n\n（若该脚本不在，直接用下面的手工对法。）\n\n手工对法——把你的 CSV 和仓库 CSV 按 Step 对齐，看这几个全局量：\n\n| 指标 | 仓库 v16 的值 |\n| --- | --- |\n| 步数 | 180（Step 1..180 连续，Day = 2×Step） |\n| 超线步数（PPF > 1.40） | **0** |\n| PPF 均值 | 1.3595 |\n| PPF 峰值 | 1.3992（第 77 步） |\n| PPF 谷值 | 1.2857 |\n| Keff 起 | 0.9968243 |\n| Keff 末 | 1.0034730 |\n| Keff 峰 | 1.0046700 |\n| 扩算到 7 候选的步数 | 9 |\n\n**判定标准**：超线数必须是 0，PPF 均值落在 1.35~1.37 之间，Keff 末值落在 1.003~1.004 之间。用 `ai_loop17.py <...> 0`（SEED=0）跑，应当与 `ai_loop16_v16.csv` **逐字段完全相同**（证据表 H1 已验证）；换其他种子则形态一致、数值有小差异（H2 的 8 条就是）。\n\n---\n\n## 第 6 步\u3000出图（10 秒）\n\n```bash\npython3 plot_loops.py .                 # 三张曲线图 + summary.txt + table.md，10 秒\npython3 lattice_plot.py 77              # 堆芯布置图，5 秒\npython3 -u proxy_check.py 20            # 代理精度对账，约 5 分钟（要真算 40 次）\npython plot_proxy.py                    # 只画 proxy_check.csv（WSL 无 matplotlib 时用 Windows 的 python）\npython plot_v17.py                      # 8 条种子的对照图（读 多起点/*.csv）\n```\n\n在当前目录生成 `fig1_keff.png`、`fig2_ppf.png`、`fig3_ppf_hist.png`、`fig4_lattice.png`、\n`fig_proxy.png`、`proxy_check.csv`、`summary.txt`、`table.md`、`fig5_multistart.png`。\n\n图里会叠画**所有** `ai_loop*.csv`。如果你只跑了 v16，图上就一条线，这是正常的——仓库里 `图/` 下那三张是作者把 11 个方案一起跑出来的。\n\n---\n\n## 已知不确定项（写论文时必须交代，别当成 bug）\n\n1. **候选抽样由 `Random(step + SEED×1000)` 决定**：同种子逐位复现（H1），换种子走另一条路线（H2）。复现仓库那条用 `SEED=0`；想看别的路线用 `SEED=1~7`。\n2. **0/180 是 v16 这一条的实测；已用 8 条独立种子复核**：5 条全程 0 超线，3 条各 1~2 步微超（最大 1.4102）。所以结论是「高概率可行」，不是「保证可行」——对外表述要按前者写。\n3. **PPF ≤ 1.40 是沿用文献口径**（同类工作 kh ≤ 1.4），**未按本机组的具体限值重新标定**。\n4. **代理是 20 维 Ridge 线性回归，不是神经网络**。实测：Keff 通道同状态排序正确 85%（相对误差中位 8e-5），**PPF 通道同状态排序正确 50%（等于瞎猜）**。所以 PPF 判定全部来自真算，代理在这一项上不承担结论（证据表 G1）。\n5. 代理对 PPF 的预测值全挤在 1.22~1.34，真值散在 1.29~1.45，**整体偏低且压缩**；这也是为什么外层必须每一步真算，不能纯靠代理走完 180 步。\n\n---\n\n## 常见报错\n\n| 现象 | 原因 |\n| --- | --- |\n| `找不到 ./rdonjon` | 不在 Donjon 根目录 |\n| `KeyError: \'s121\'` | 续跑起始步超过已有快照；先确认 `states_v16/` 或 `states_v13.npz` 里有 s121 |\n| `@TINST: TIME ALREADY SPECIFIED` | k=0（不换料）那步只能写一段 `TIME 2.0 DAY`，写两段就报这个 |\n| 两步同时跑、CSV 行号错乱 | 两个实例共用一个 `data/Candu6.x2m`，必须串行 |\n| 图里中文变方框 | `plot_loops.py` 用的是 DejaVu，标题全英文，正常；若要中文改字体 |\n\n---\n\n## 一句话总结复现链\n\n`check_env.py` → `probe_next.py`（官方 0.9962499 必须对上）→ `ai_loop16.py 1`（链路通）→ `ai_loop16.py 180`（75 分钟）→ 对表（0 超线）→ `plot_loops.py`。\n'),
    ('换料闭环/证据表.md', '证据表', '# 证据表\n\n每条结论对应一份可查的原始数据 + 一条能自己重跑的命令。**结论全部来自 DONJON 真算；代理只负责排序，不产生任何结论。**\n\n表里"复核"一栏写的都是能在 Donjon 根目录直接照抄的命令。\n\n---\n\n## A. 地基：状态续算与历史重算（这是后面一切的前提）\n\n| # | 结论 | 证据 | 复核 |\n| --- | --- | --- | --- |\n| A1 | 官方算例能逐位复现：Keff **0.9962499**，与 deck 里写死的断言差 **0.0e+00** | `probe_next.py` A 项；官方 deck 断言见 `官方算例/Candu6.txt` 第 155~156 行 | `python3 -u probe_next.py` |\n| A2 | 官方那次 PPF = **1.2692**（3.1 天烧深，Q12/O01/D15/M02 全 `+8`） | 同上 A 项输出 | 同上 |\n| A3 | 从第 28 步快照重跑第 29 步原动作（D12 −8、V06 +8、E09 −8、R14 +8），得 Keff **1.0009260**、PPF **1.4289**，与连续跑到底**逐位一致** | `probe_next.py` D 项 | `python3 -u probe_next.py`（D 项） |\n| A4 | 4560 束 `BURN-INST` 全量导出→写回 `SetBurnup.c2m` 的 `INST-BVAL` 段（5 个一行、`%12.5f`），是"从任意第 n 步重算"的实现方式 | `ai_loop16.py` 中 `dump_state` / `write_burnup` 段；`探针/dump_state.py` | 跑 1 步后 `diff <(head -n +1 data/Candu6_proc/SetBurnup.c2m) 备份` 看段结构 |\n| A5 | 索引读法：层优先，第 c 通道第 j 层 = `(c−1)+380×(j−1)`，数组要 `reshape(12,380).T` 才是 (380,12) 的正确视图 | 早期用 `reshape(380,12)` 得到的结论全部作废 | `python3 探针/map_channels.py` 重建栅格，看形状是否与 `channels_list.txt` 的 A~W × 01~22 排布吻合 |\n\n**A1+A3 合起来是本项目的可信度来源**：前者证明"读写等价于原生计算"，后者证明"从中间状态出发等价于从头跑"。没有这两条，每步只真算 3 个候选就是没有依据的赌博。\n\n---\n\n## B. 方向策略：三次证伪\n\n| # | 结论 | 证据 | 复核 |\n| --- | --- | --- | --- |\n| B1 | 「排热端」是唯一可用的方向规则（`sgn = +8 if A ≥ B else −8`，A/B 为层 5–12 / 层 1–8 均值） | `存档/ai_loop12_v12_m0.csv`（= v11 策略）30 步 PPF 均 1.3423 | `python3 交接核对.py 存档/ai_loop12_v12_m0.csv` |\n| B2 | 棋盘（邻接反号）30 步 PPF 均 **1.3423**、峰 1.4184、1 步超，但 Keff **−3.3e-5/步**（30 步掉 1.0e-3，外推 180 步约 0.985 欠临界） | `存档/ai_loop12_v12_m1.csv` | `python3 交接核对.py 存档/ai_loop12_v12_m1.csv`，看 Keff 起末差 |\n| B3 | 逐次交替策略峰 **1.4681**、3 步超（最差） | `存档/ai_loop12_v12_m3.csv` | 同上 |\n| B4 | 混合策略 TAU=0.10 时 `Flips` 全 0，序列与 v11 **逐位相同**（等于没生效）；TAU=0.30 到 60 步峰 **1.4997**、20/60 超 | `存档/ai_loop12_v12_m2_t010.csv`、`..._t030.csv` | 对比 m0 与 t010 的 `Channels` 列，应完全一致 |\n| B5 | 机制：三种坏方向都把全场 |A−B| 从 **1966** 拉到 **2691**（+37%）、最高束燃耗 9886→**12262**（+26%），与 PPF 相关 **+0.78/+0.81**；排热端下两量稳定（1951→1893、9886→9915），相关 **−0.07/−0.12** | 60 步快照实测，记录在 `../SOMESTUFFS/方向策略三次证伪.md` | 用 `states_v13.npz` 的 s060 重算这两个统计量 |\n\n---\n\n## C. 「少换料」为什么不行（v13 / v14 / v15）\n\n| # | 结论 | 证据 | 复核 |\n| --- | --- | --- | --- |\n| C1 | 降 k 阶梯（k4→k3→k2）180 步 **4 步超线**（122/123/132/133），峰 1.4159，Keff 末 1.0031360 | `存档/ai_loop13_v13.csv` | `python3 交接核对.py 存档/ai_loop13_v13.csv` |\n| C2 | 扫 k 到 0 + 债务补偿会**崩**：第 22 步起连续 k=0，125 步里 **104 步没换料**，Keff 从 1.0015 掉到 **0.9186**，债务滚到 415 | `存档/ai_loop14_v14.csv` | 数 `k=0` 的行数：应 ≥100 |\n| C3 | 加刹车（只允许 k=4 后降档、k=0 最多一步）仍 **9 步超线**（114、122–127、135、136），峰 **1.4628**（第 125 步） | `存档/ai_loop15_v15.csv` | 同上，看超线分布 |\n| C4 | **少换料是延迟引信**：v15 第 113 步 k=0 当步 1.3943（看着还行），第 114 步直接 **1.4361**；v13 同处 k=4 则 1.3471→**1.3491** | 两版 CSV 第 113/114 行 | `grep -E "^11[34]," 存档/ai_loop15_v15.csv 存档/ai_loop13_v13.csv` |\n| C5 | **混沌敏感性**：v15 与 v13 前 49 步逐位相同，第 50 步只差 0.007（1.3989 vs 1.3919），第 114 步差 0.087，第 125 步 1.4628 vs 1.3555 | 同上两版 CSV | 逐行 diff 前 49 步应无差异 |\n| C6 | 「从中途快照演练」**不能预测**一次全新全长跑：从 v13 的 s121 起跑 v15 得 0/24 全过，但全长跑 9 超线 | v15 演练日志 vs `ai_loop15_v15.csv` | 结论已写进 `../SOMESTUFFS/从降k到选道.md` |\n\n---\n\n## D. 决定性实验：换"冷的通道"（probe_min）\n\n固定 4 通道、只改"选哪 4 个"，各真算一次，每次约 6 秒。\n\n| 状态 | 最热 4 | 热 5–8 | 热 9–12 | **热 13–16** |\n| --- | --- | --- | --- | --- |\n| s121（第 122 步前，最热 Q10/G10/J08/U11） | 1.4349 / 1.0030930 | 1.4166 / 1.0030460 | 1.4247 / 1.0030090 | **1.3681 / 1.0029150** |\n| s131（第 132 步前，最热 M13/M10/O05/P15） | 1.4068 / 1.0035420 | 1.4420 / 1.0033580 | **1.3603 / 1.0032230** | 1.3989 / 1.0032780 |\n\n| # | 结论 | 证据 | 复核 |\n| --- | --- | --- | --- |\n| D1 | **换冷通道在 PPF 与 Keff 上双赢**，每次只付 1~3e-4 Keff | 上表；`探针/probe_min.py` | `python3 -u 探针/probe_min.py`（需 `states_v13.npz` 在根目录） |\n| D2 | 对照"降 k"：s121 最优 k=1 → 1.3853 / 1.0025310；s131 最优 k=0 → 1.3880 / 1.0026740。**都不如换冷通道** | `探针/probe_zero.py` | `python3 -u 探针/probe_zero.py` |\n| D3 | 病根：候选池一直被限制在"最热前 10 通道"（`order[:POOL]`），代理也只在 10 个里排，**算法从没机会考虑较冷的通道**；而最热通道本身是峰源，往峰上加料必然抬高 PPF | `ai_loop15.py` 的 `POOL` 行；v16 把它改成 30 + 1400 组均匀抽样 | `grep -n "POOL" 存档/ai_loop15.py ai_loop16.py` |\n\nD3 是本轮真正的转折点：**不是"换几个"的杠杆，是"换哪个"的杠杆。**\n\n---\n\n## E. 最终结果（v16）\n\n| # | 结论 | 证据 | 复核 |\n| --- | --- | --- | --- |\n| E1 | 180 步 **0 步超 1.40**；PPF 均 **1.3595**、峰 **1.3992**（第 77 步）、谷 1.2857 | `ai_loop16_v16.csv` | `python3 交接核对.py ai_loop16_v16.csv` |\n| E2 | Keff **0.9968243 → 1.0034730**，峰 1.0046700 | 同上 | 同上 |\n| E3 | 171 步常态真算 3 个，9 步扩算到 7 个（第 25/26、115/116、121/122、141/142、164 步）；19 步在 1.39 以上 | CSV 的 `Ladder` 列 = `k4x7` 的行 | `grep -c "k4x7" ai_loop16_v16.csv` 应为 9 |\n| E4 | 四版对照，v16 两项指标同时最优 | v11 17 超 / 峰 1.4463 / 末 1.0033770；v13 4 超 / 1.4159 / 1.0031360；v15 9 超 / 1.4628 / 1.0005650；v16 **0 超 / 1.3992 / 1.0034730** | `python3 换料闭环/plot_loops.py .` 生成的 `summary.txt` 一行一版 |\n| E5 | 上一阶段（第 8 节点）旧闭环：Keff 0.9960→0.9982、175/180 步在 1.4 内（5 步超、峰 1.4214）、全程约 20 分钟 —— **v16 在两项指标上都更好** | `../SOMESTUFFS/Material/BP/optimization_history_closedloop.csv` | `python3 交接核对.py ../SOMESTUFFS/Material/BP/optimization_history_closedloop.csv` |\n| E6 | 数据自洽：180 行、步号 1–180 连续、Day=2×Step、通道数=k、选中 PPF 均在 Cands 内、无空值 | 脚本逐项检查 | `python3 交接核对.py` 输出"全部通过" |\n\n---\n\n## F. 口径与边界（对外表述要照抄的部分）\n\n| # | 事实 | 依据 |\n| --- | --- | --- |\n| F1 | 换料率 **k=4 / 步 = 2 通道/满功率天**，与文献口径一致（秦山三期 380 通道） | 王德营篇；`../SOMESTUFFS/CANDU堆长周期连续换料AI优化.md` |\n| F2 | 代理是 **20 维 Ridge 线性回归**，硬编码 `MEAN/SCALE/COEF_K/COEF_P`，`B=[0.99228, 1.34576]`；**结构上只支持 k=4**（k≠4 会 ValueError）。**成色见 G1：Keff 通道可用、PPF 通道失效**，本阶段所有判定均来自真算 | `ai_loop16.py` 顶部常量 | `grep -n "COEF_K\\|B = \\[" ai_loop16.py` |\n| F3 | **没有神经网络**。上一阶段（第 8 节点）才是 BP 代理，权重在 `../SOMESTUFFS/Material/BP/weights.npz` | 同上 |\n| F4 | PPF ≤ 1.40 **沿用文献同类工作 kh ≤ 1.4，未按本机组具体限值重新标定** | 刘仕倡篇第 107 行起 | 见 `papers/` |\n| F5 | 这套叫**代理辅助的逐步约束优化 / 滚动优化（receding horizon = 1）**，通俗说"代理加速的逐步贪心闭环"；**是贪心，不保证全局最优** | — | — |\n| F6 | 标定账：2 天燃耗掉 Keff ≈ 8.5e-4；每换 1 个热通道补 ≈ 2.0e-4；k=4 净 +8.26e-5 | `../SOMESTUFFS/从降k到选道.md` | — |\n\n---\n\n## G. 代理精度与旧版对照（2026-11 补）\n\n| # | 结论 | 证据 | 复核 |\n| --- | --- | --- | --- |\n| G1 | **Keff 代理可用、PPF 代理失效**：20 状态 × 2 动作共 40 条，Keff MAE 1.30e-3、相关 0.84、同状态内排序正确 17/20=85%、去状态偏差后相对误差中位 8e-5；PPF MAE 0.1047、相关 0.19、排序正确 10/20=**50%**、偏差>0.02 占 97.5% | `proxy_check.csv`（40 行原始对账）、`图/fig_proxy.png` | `python3 -u proxy_check.py 20` 出数（约 5 分钟），`python plot_proxy.py` 只画图 |\n| G2 | 第 8 阶段旧闭环（BP 代理）与 v16 同图对照：旧版 5 步超线、峰 1.4214；v16 0 步、峰 1.3992 | `图/fig2_ppf.png`、`图/table.md` 的最后一行 | `python3 plot_loops.py .`（自动带出旧闭环） |\n| G3 | v16 相对 v11 的增益与代理无关：两者同为 k=4、同一判据（PPF≤1.400 取 Keff 最高），唯一差别是候选池（v11 只取最热前 10；v16 扩到前 30 并强制送 最热4 / 冷窗 进真算） | v11 17 超线 vs v16 0 超线；`图/table.md` | 读两份 CSV 直接对齐 |\n\n## H. 复现性与多起点（v17）\n\n| # | 结论 | 证据 | 复核 |\n| --- | --- | --- | --- |\n| H1 | 同一种子重跑 180 步逐字段一致（s0 与 v16 全 180 行相同）→ 闭环是确定性的 | `多起点/ai_loop17_s0.csv` | 与 `ai_loop16_v16.csv` 逐行比 |\n| H2 | 换种子跑 8 条：5 条 0 超线，3 条 1~2 步微超（最大 1.4102）→ 全程可行是高概率而非保证 | `多起点/` 全部 CSV、`图/fig5_multistart.png` | 跑 `plot_v17.py` 或读 `多起点.md` |\n\n---\n\n## 一句话\n\n**能站住的结论只有 E1~E6 和 A1~A3；B/C/D 是"为什么最后长成这样"的排除记录，价值在于证明走过的岔路都被排除过，不在于它们本身的结果。**\n'),
    ('换料闭环/多起点.md', '多起点对照', '# 多起点对照（v17，8 条独立种子）\n\n同一条规则、同一初始态、同一判据（PPF ≤ 1.400 里取 Keff 最高），只把每步候选抽样的随机种子换掉（SEED 0~7），各跑 180 步。判定全部来自 DONJON 真算。\n\n| 种子 | 超线步 | PPF 均值 | PPF 峰 | Keff 末 |\n| --- | --- | --- | --- | --- |\n| s0 | **0** | 1.3595 | 1.3992 | 1.0034730 |\n| s1 | 1（第 30 步 1.4082） | 1.3630 | 1.4082 | 1.0034710 |\n| s2 | 1（第 30 步 1.4049） | 1.3618 | 1.4049 | 1.0034600 |\n| s3 | 2（第 116、117 步） | 1.3648 | 1.4102 | 1.0037280 |\n| s4 | **0** | 1.3627 | 1.4000 | 1.0037330 |\n| s5 | **0** | 1.3611 | 1.4000 | 1.0036980 |\n| s6 | **0** | 1.3640 | 1.3994 | 1.0035390 |\n| s7 | **0** | 1.3635 | 1.3999 | 1.0029910 |\n\n## 三条结论\n\n1. **8 条里 5 条全程 0 超线**（s0、s4、s5、s6、s7）。所以"180 步不越 1.40"不是某一条运气好撞出来的，而是这套规则的高频结果。\n2. **3 条各 1~2 步越线，最大 1.4102**（越线幅度 ≤ 0.0102，且不连续、不成片）。这说明规则本身**不是"保证可行"，而是"高概率可行"**——单步贪心在混沌闭环里偶尔会踩一下线，下一步自己又回来。这是论文里必须写出来的边界，不是瑕疵。\n3. 8 条的 **PPF 均值都在 1.359~1.365**，末 Keff 都在 1.0029~1.0037，互相之间差不到 8e-4。说明换种子只换路线，不换水平。\n\n## 主结果取哪条\n\n取 **s6**：0 超线，PPF 峰 1.3994（8 条里 0 超线组里最稳的一条），Keff 0.9968243→1.0035390。s0 虽峰更低（1.3992），但它就是 v16 的重跑（见下），适合当"复现性"的证据，不适合再当"新结果"。\n\n## 复现性（顺手做掉的一条硬证据）\n\n`s0` 与 `ai_loop16_v16.csv` 比对：**180 行、每个字段完全相同**（Keff、PPF、选中的通道、方向、各候选真算值全一致）。\n\n原因：v17 的种子是 `step + SEED×1000`，SEED=0 时与原版 `step` 相同。所以这等于把 v16 原封不动重跑了一遍，结果逐位复现。\n\n→ 结论：**给定同一随机种子，整套闭环是确定性的**，结果不是手工挑出来的。这条回答的是"你这结果能不能重来"，与上面 8 条回答的"能不能换个路线也成"是两件事，都要有。\n'),
    ('换料闭环/图/README.md', 'fig1_keff.png', '# 图/\n\n本轮的正式结果图。由 `../plot_loops.py` 生成，命令：\n\n```bash\ncd /你的路径/Donjon\npython3 ../换料闭环/plot_loops.py .        # 或在根目录：python3 plot_loops.py\n```\n\n脚本把四件产物写在**当前目录**，跑完手动放进这里：\n\n```bash\nmv fig1_keff.png fig2_ppf.png fig3_ppf_hist.png fig4_lattice.png fig_proxy.png fig5_multistart.png summary.txt table.md 换料闭环/图/\n```\n\n| 文件 | 内容 | 图注建议 |\n| --- | --- | --- |\n| `fig1_keff.png` | Keff vs 天数（180 步 = 360 天），11 个方案叠画，图例带起止值 | 各换料策略的 k_eff 随时间变化 |\n| `fig2_ppf.png` | PPF vs 天数，1.40 虚线，违规点红叉 | 功率峰因子；红叉为越过 1.40 的步；v16 无红叉 |\n| `fig3_ppf_hist.png` | PPF 分布直方图，1.40 竖线 | PPF 分布；v16 整体左移且右尾不越线 |\n| `fig4_lattice.png` | `../lattice_plot.py` 出：左=各通道被换次数，右=指定步 4 通道与方向 | CANDU-6 通道布置与换料分布 |\n| `fig5_multistart.png` | `../plot_v17.py` 出：8 条种子的 PPF 与 Keff 叠画，越线的点标红 | 多起点稳健性：5/8 全程 0 超线 |\n| `fig_proxy.png` | `../plot_proxy.py` 出：代理 vs 真算散点（只读 `../proxy_check.csv`） | 代理模型精度：Keff 可用、PPF 失效 |\n| `summary.txt` | 11 个方案数值汇总（步数、起止 Keff、每步漂移、PPF 均值/峰、违规数），纯文本可直接粘成表格 | 各策略结果对比表 |\n\n图里只读 `ai_loop*.csv`，按文件名认方案（映射见 `plot_loops.py` 第 20~31 行 `LABEL`）。只跑过 v16 的话，图上只有一条线，这是正常的。\n\n`CANDU堆AI换料优化项目交接评估.png` 也放这里——汇报用，不进论文。\n\n## 出版级图（300 dpi，中文字体）\n\n投稿要求 300 dpi、16 cm 宽，上面那批图是 150 dpi、英文轴标签，看结果够用，不能直接排版印刷。\n下面两个脚本出 300 dpi 的高清版，都放在 Donjon 根目录跑，产物落在 `高清图/`：\n\n```bash\ncd /你的路径/Donjon\npython3 plot_paper.py          # 出 fig2_keff / fig3_ppf / fig4_ppf_hist / fig5_multistart + table2.md\npython3 fig1_flow.py           # 出 fig1_flow.png（闭环流程框图）\n```\n\n| 编号 | 文件 | 内容 | 怎么来 |\n| --- | --- | --- | --- |\n| 图 1 | `fig1_flow.png`（写在 Donjon 根目录） | 闭环流程框图（读状态 → 拼候选池 → 代理排序 → 真算 → 取最优 → 写回） | `fig1_flow.py`，不读数据，随跑随出 |\n| 图 2 | `高清图/fig2_keff.png` | k_eff 随时间：v16 / v11 / v13 / 旧闭环 | `plot_paper.py` |\n| 图 3 | `高清图/fig3_ppf.png` | PPF 随时间，1.40 虚线与越线标记 | 同上 |\n| 图 4 | `高清图/fig4_ppf_hist.png` | v11 与 v16 的 PPF 分布 | 同上 |\n| 图 5 | `高清图/fig5_multistart.png` | 8 条种子：5 条不越线、3 条各 1~2 步微超 | 同上 |\n| 表 2 | `高清图/table2.md` | 四方案数值对照（步数、起止 k_eff、PPF 均/峰、越线步） | 同上 |\n\n`plot_paper.py` 会自动在根目录、`存档/`、`SOMESTUFFS/Material/BP` 里找对应的 CSV，缺哪个跳过并在屏幕说明，不会报错停住。\n\n`高清图/` 是**本地产物**，只为你自己排版用，不入库；进仓库的只有 `fig1_flow.png`（流程框图，源码 `fig1_flow.py`）。仓库里不放任何成稿、提纲或投稿材料。\n'),
    ('换料闭环/交接核对.py', '交接核对', '#!/usr/bin/env python3\n# -*- coding: utf-8 -*-\n"""\n交接核对.py —— 只检查一个 CSV 自洽不自洽，不重算。\n\n用法：\n    python3 交接核对.py                       # 默认查 ./ai_loop16_v16.csv\n    python3 交接核对.py 我的.csv               # 查指定文件\n    python3 交接核对.py 我的.csv 仓库的.csv     # 再加一个：跟参考结果比全局量\n\n检查的都是"不需要 DONJON 就能判"的硬条件。全部 OK 才说明这份 CSV\n是可解释的，能拿去和别的方案比。\n"""\nimport csv\nimport os\nimport sys\n\nCAP = 1.40\n\n\ndef load(p):\n    return list(csv.DictReader(open(p, encoding="utf-8-sig")))\n\n\ndef check(p):\n    R = load(p)\n    bad = []\n\n    # 1. 步号连续\n    steps = [int(r["Step"]) for r in R]\n    if steps != list(range(steps[0], steps[0] + len(R))):\n        bad.append("步号不连续：%s" % steps[:10])\n\n    # 2. Day = 2*Step\n    off = [r["Step"] for r in R if int(r["Day"]) != 2 * int(r["Step"])]\n    if off:\n        bad.append("Day≠2×Step 的行：%s" % off[:10])\n\n    # 3. 通道个数 = k\n    cnt = []\n    for r in R:\n        names = [x for x in r["Channels"].replace("\'", "").replace(\'"\', "")\n                 .strip("[]").split(",") if x.strip()]\n        if len(names) != int(r["k"]):\n            cnt.append(r["Step"])\n    if cnt:\n        bad.append("通道数≠k 的行：%s" % cnt[:10])\n\n    # 4. 选中的 PPF 必须出现在 Cands 里\n    miss = []\n    for r in R:\n        cs = [float(x) for x in r["Cands"].replace(";", " ").split() if x]\n        if not any(abs(float(r["Real_PPF"]) - v) < 1e-4 for v in cs):\n            miss.append(r["Step"])\n    if miss:\n        bad.append("选中 PPF 不在候选里的行：%s" % miss[:10])\n\n    # 5. 空值\n    empty = [r["Step"] for r in R\n             if not r.get("Real_Keff") or not r.get("Real_PPF")]\n    if empty:\n        bad.append("有空值的行：%s" % empty[:10])\n\n    # 6. 违规数（这是业务判据，不算错，只报告）\n    viol = [r["Step"] for r in R if float(r["Real_PPF"]) > CAP]\n\n    keff = [float(r["Real_Keff"]) for r in R]\n    ppf = [float(r["Real_PPF"]) for r in R]\n\n    print("文件：%s" % p)\n    print("  行数            %d" % len(R))\n    print("  PPF   均值/峰/谷  %.4f / %.4f / %.4f" % (sum(ppf) / len(ppf), max(ppf), min(ppf)))\n    print("  Keff  起/末/峰    %.7f / %.7f / %.7f" % (keff[0], keff[-1], max(keff)))\n    print("  超 %.2f 的步数    %d" % (CAP, len(viol)))\n    if viol:\n        print("  违规步          %s" % viol[:20])\n\n    print("  自洽检查：", "全部通过" if not bad else "")\n    for b in bad:\n        print("    [FAIL] %s" % b)\n    return dict(n=len(R), ppf_avg=sum(ppf) / len(ppf), ppf_max=max(ppf),\n                ppf_min=min(ppf), k0=keff[0], keff_end=keff[-1],\n                keff_max=max(keff), viol=len(viol), bad=bad)\n\n\ndef main():\n    a = sys.argv[1:]\n    p = a[0] if a else "./ai_loop16_v16.csv"\n    if not os.path.exists(p):\n        print("找不到 %s；请把路径传进来" % p)\n        sys.exit(1)\n    mine = check(p)\n\n    if len(a) > 1:\n        print("\\n---- 与参考对比：%s ----" % a[1])\n        ref = check(a[1])\n        print("\\n  %-16s %12s %12s" % ("指标", "你的", "参考"))\n        for k, fmt in [("n", "%d"), ("ppf_avg", "%.4f"), ("ppf_max", "%.4f"),\n                       ("ppf_min", "%.4f"), ("k0", "%.7f"),\n                       ("keff_end", "%.7f"), ("keff_max", "%.7f"), ("viol", "%d")]:\n            print("  %-16s " % k + (fmt % mine[k]).rjust(12) + (fmt % ref[k]).rjust(13))\n        print("\\n  判定：超线数应为 0；PPF 均值落 1.35~1.37；Keff 末落 1.003~1.004。")\n        print("  逐位一致不是必须的（抽样无固定种子），形态一致即可。")\n\n\nif __name__ == "__main__":\n    main()\n'),
    ('项目总览.md', '要解决的问题', '# CANDU-6 不停堆 360 天换料优化 · 项目总览\n\n一页看完：要做什么、做到哪了、文件在哪、怎么验。\n\n---\n\n## 一、要解决的问题\n\nCANDU-6 是重水堆，**不停堆**连续换料：每 1~2 天从通道两端推入新组件、挤出旧组件。要给出一整年（360 天）的换料序列，并且全程安全。\n\n| 项 | 设定 |\n| --- | --- |\n| 总时长 | 360 天 = **180 步**，每步 2 天（0.8 + 1.2 两段 TIME） |\n| 每步动作 | 4 个通道 × `±8` 组件（`+8` 从第 1 层端推入，`−8` 反之） |\n| 换料率 | 4 通道 / 2 天 = **2 通道/满功率天**（与文献口径一致） |\n| 硬约束 | **PPF ≤ 1.40** |\n| 目标 | **Keff 尽可能高**（不追 1.000 精确，追高） |\n| 初始态 | 官方 Candu6 算例（可复现优先） |\n| 求解器 | DONJON 5（CLE-2000 未用） |\n\n对标：霍小东 2005（GA）、刘仕倡（PSO）、王端（BPANN）。\n\n---\n\n## 二、当前状态\n\n**v16 已是可用结果：180 步 0 步超 1.40，Keff 0.9968243 → 1.0034730。**\n\n| 版本 | 超线步数 | PPF 峰 | Keff 末 |\n| --- | --- | --- | --- |\n| v11（固定 k=4，选最热 4 个） | 17 / 180 | 1.4463 | 1.0033770 |\n| v13（k 阶梯 k4→k3→k2） | 4 / 180 | 1.4159 | 1.0031360 |\n| v15（扫 k + 刹车） | 9 / 180 | 1.4628 | 1.0005650 |\n| **v16（固定 k=4 + 选道搜索）** | **0 / 180** | **1.3992** | **1.0034730** |\n\n| **v17（8 条独立种子）** | **5 条 0 超线 / 3 条 1~2 步微超** | 0 超线组最好 1.3994 | 1.0029~1.0037 |\n\n**已做两件复核**：① 同种子重跑（SEED=0）与 v16 **逐字段一致**，闭环是确定性的；② 换 8 个种子各跑一条，5 条全程 0 超线、3 条各 1~2 步微超（最大 1.4102）。所以「180 步不越线」是**高概率结果**，不是保证。主结果取 `s6`（峰 1.3994，末 Keff 1.0035390）。\n\n---\n\n## 三、走过的路（五个阶段）\n\n| 阶段 | 干了什么 | 结论 | 记录 |\n| --- | --- | --- | --- |\n| 1–2 | 跑通官方算例、Python 拼 x2m 批量调 DONJON | 单次 3~4 秒，Keff 与官方一致 | `SOMESTUFFS/CANDU6运行报告1.md`、`CANDU6批量運行.md` |\n| 3–6 | PSO / GA / DBO 做**单周期**布阵优化 | 都能超过官方序列；DBO 最差（取整后阶梯停滞） | `pso搜索最佳序列报告.md`、`PSO与GA单时间步模拟.md`、`GA vs PSO k 20代.md`、`dbo测试.md`、`禁忌搜索.md` |\n| 7 | 多步串联，模拟不停堆 | 30 天：对照组 Keff 一直掉，PSO 组稳 | `多时间步模拟计算.md` |\n| 8 | 旧 BP 代理 + 闭环，跑满 360 天 | Keff 0.9960→0.9982，175/180 在 1.4 内，20 分钟 | `CANDU堆长周期连续换料AI优化.md` |\n| 9 | **解决历史重算**：导出/写回 4560 束燃耗场 | "从第 n 步重算"从 15 分钟变 **5 秒** | `状态续算与历史重算.md` |\n| 10–11 | 方向策略三次证伪 → 从降 k 到选道 | **v16 0/180** | `方向策略三次证伪.md`、`从降k到选道.md` |\n\n**第 9 阶段是整个项目的支点**：没有它，每步只能真算 1 个动作（15 分钟），PSO 一代都跑不动；有了它，每步能真算 3~7 个候选，才谈得上"每步做决策"。\n\n---\n\n## 四、这一阶段的方法叫什么\n\n**逐步滚动的约束搜索（receding horizon = 1），判定全部来自真算。**\n\n每一步解一个离散约束问题：在候选动作集（1400 组均匀抽样，来自最热前 30 通道）里 **max Keff s.t. PPF ≤ 1.40**，常态真算 3 个、逼近线时扩到 7 个，**判定只看真算值**。\n\n代理（20 维 Ridge）只在 Keff 上起作用（同状态排序正确 85%）；PPF 那一路实测排序正确率 50%，等于失效，所以 PPF 从不交给它。真正决定结果的是**候选池里强制拼进「最热 4」与「冷窗 4」两类候选**，让真算在两种极端之间做出选择——这一条有 A/B 对照：同样的 k、同样的判据，v11 只从最热前 10 里挑，17 步超线；v16 换成前 30 + 强制冷窗，0 步超线。\n\n**为什么不用整序列 PSO/GA**：一条序列 = 720 个决策，评价一次要跑 180 步 ≈ 15 分钟；种群 30 × 50 代 = 1500 次 ≈ **375 小时**，不可行。文献的 PSO/GA 优化的是**单周期一个布阵**（一个个体一次堆芯计算），粒度不同。而我们单步的候选空间只有 C(30,4)=27405 组，随机抽 1400 组、真算 3 个，一步约 20 秒——先用多点真算把可行域探出来，比让 PSO 在 27405 维里迭代更省，也更容易看出「为什么超线」。\n\n**诚实边界**：这是贪心，不保证全局最优。价值在于把"单步各自最优"（v11，17 步超线）升级为"全程不越界"。\n\n---\n\n## 五、文件地图\n\n```\nDONJON/\n├── README.md                 ← 操作手册（怎么装、怎么跑；第八节是本轮）\n├── 项目总览.md               ← 你正在看的这份\n├── check_env.py              ← 环境自检\n├── channels_list.txt         ← 380 通道名单（顺序不能改，改了代理要重训）\n├── 换料闭环/                 ← ★ 本轮主结果\n│   ├── 复现指南.md           ← 从干净机器到 0/180 的步骤\n│   ├── 证据表.md             ← 每条结论 → 证据 → 复核命令\n│   ├── README.md             ← 跑法、续跑、CSV 列说明\n│   ├── ai_loop16.py          ← v16 主程序（SEED 固定，逐位可复现）\n│   ├── ai_loop17.py          ← 同上 + SEED 参数（多起点用）\n│   ├── 多起点.md             ← 8 条种子的结果与结论\n│   ├── 多起点/               ← 8 份 CSV（s0~s7）\n│   ├── ai_loop16_v16.csv     ← 最终 180 步序列\n│   ├── states_v16.npz        ← 每步燃耗场快照\n│   ├── plot_loops.py         ← 曲线图\n│   ├── lattice_plot.py       ← 堆芯布置图\n│   ├── plot_v17.py           ← 8 条种子对照图\n│   ├── proxy_check.py        ← 代理精度对账（要真算）\n│   ├── plot_proxy.py         ← 只画对账散点\n│   ├── 交接核对.py           ← 只查 CSV 自洽、不重算\n│   ├── 图/                   ← fig1~5 + summary.txt + table.md（论文可直接用）\n│   ├── 探针/                 ← 6 秒级单点实验\n│   ├── 工具/                 ← 抓数/解析/重放/校验脚本\n│   ├── 记录/                 ← step1 燃耗写回的原始数值\n│   ├── 官方算例/Candu6.txt   ← 官方 deck（换料段 72~80 行）\n│   └── 存档/                 ← v1~v15 代码与 CSV（含失败版，负对照）\n├── 多时间步/                 ← 第 7~8 阶段：多步串联、旧 BP 代理闭环\n├── 自动化/                   ← 第 3~6 阶段：PSO / GA / 通道提取\n├── 禁忌搜索/                 ← 第 6 阶段\n├── DBO/                      ← 第 6 阶段对照\n└── SOMESTUFFS/               ← 每个阶段的经过与原始数据\n```\n\n---\n\n## 六、验证顺序（也是导师上手顺序）\n\n1. `python3 check_env.py` —— 全绿\n2. `python3 -u probe_next.py` —— **官方 Keff 必须出 0.9962499，差 0.0**（这是可信度的地基）\n3. `python3 -u ai_loop16.py 1 3 4 1.400 1.400 1 1.385 7` —— 链路通，8 秒\n4. `python3 -u ai_loop16.py 180 3 4 1.400 1.400 1 1.385 7` —— 60~75 分钟\n5. `python3 交接核对.py` —— 应报 0 超线\n6. `python3 plot_loops.py` —— 出三图\n\n---\n\n## 七、已知边界（对外报告必须交代）\n\n1. **0/180 是实测，不是保证**。已用 8 条独立种子复核：5 条全程 0 超线，3 条各 1~2 步微超（最大 1.4102）。对外表述应写「高概率可行」，不能写「方法保证可行」。峰 1.3992 距线 0.0008，属约束下最大化的正常性质。\n2. **抽样种子由 `step + SEED×1000` 决定**：同种子逐位复现（H1 已验证），换种子走另一条路线（H2）。复现仓库那条用 SEED=0。\n3. PPF ≤ 1.40 沿用文献口径（同类工作 kh ≤ 1.4），**未按本机组限值重新标定**。\n4. 代理是 **Ridge 线性回归**，**不是神经网络**；只排序，不产生结论。实测（`proxy_check.py`，20 状态 40 动作）：\n   Keff 通道可用——相关系数 0.84、同状态内排序正确 85%、去状态偏差后相对误差中位 **8e-5**（与候选间真实差 1e-4 同量级）；\n   PPF 通道**失效**——相关系数 0.19、同状态内排序正确 **50%**（等于瞎猜），预测值全挤在 1.22~1.34、真值散在 1.29~1.45。\n   因此 **PPF 判定全部来自真算，代理在这一项上不承担任何结论**。所有 180 步数值都是 DONJON 真算输出，不受代理精度影响。\n5. **贪心**，不保证全局最优。\n6. 上一阶段的 5 步超线（峰 1.4214）是旧闭环（第 8 阶段 BP 代理）的结果，与本轮 v16 不是同一套代码。\n\n---\n\n## 八、还没做的\n\n- **论文**：唯一还没动的大件。素材、图、证据编号都已就位，缺的是成稿。\n- **（可选）再加 8 条种子**：凑 16 条统计通过率，一晚的事，不影响已有结论。\n- 已完成、不必再做：重复性验证（H1 逐字段一致）、多起点复核（H2，8 条）、代理对账（G1）。\n- 旧阶段目录（`多时间步/`、`自动化/`、`禁忌搜索/`、`DBO/`）尚未按新体例补节点文档，只有 SOMESTUFFS 里各阶段的记录。\n'),
    ('SOMESTUFFS/README.md', '第 1 篇', '## DONJON\n\nDONJON 本身比较简单：CLE-2000 在 DRAGON 那块已经学得差不多了，DONJON 剩下的只是学模块，用到哪个学哪个就行。\n\n这个文件夹不是教程，是**这个课题每个阶段干了什么**的记录。怎么跑代码看上一级（[../README.md](../README.md)），这里只放记录和原始数据。\n\n### 一、每个阶段做了什么\n\n| # | 文档 | 干了什么 | 结果 |\n| --- | --- | --- | --- |\n| 1 | [CANDU6运行报告1](./CANDU6运行报告1.md) | 跑通官方算例，改两根通道的换料 | Keff 0.99625 与官方一致；改后 0.99601（要先注释掉算例里的 ASSERT） |\n| 2 | [CANDU6批量運行](./CANDU6批量運行.md) | Python 生成 x2m、批量调 DONJON、抓 Keff | 打通自动化，单次 3~4 秒 |\n| 3 | [pso搜索最佳序列报告](./pso搜索最佳序列报告.md) | 批量脚本改成函数，接上 PSO | 通道清单改从 `SetFuelMap.c2m` 提，`.result` 里会抠到空通道 |\n| 4 | [PSO与GA单时间步模拟](./PSO与GA单时间步模拟.md) | PSO / GA 加 Keff+PPF 奖惩 | 都跑出超过官方序列的 Keff |\n| 5 | [GA vs PSO k 20代](./GA%20vs%20PSO%20k%2020代.md) | 20 代收敛对比 | 单次数据，两者互有胜负 |\n| 6 | [dbo测试](./dbo测试.md) | 加 DBO 对照 | 最差，连续空间取整后阶梯式停滞 |\n| 7 | [多时间步模拟计算](./多时间步模拟计算.md) | 多步串联，模拟不停堆 | 30 天试跑：对照组 Keff 一直掉，PSO 组稳 |\n| 8 | [CANDU堆长周期连续换料AI优化](./CANDU堆长周期连续换料AI优化.md) | 代理模型 + 闭环，跑满 360 天 | Keff 0.9960→0.9982，PPF 175/180 步在 1.4 内，全程约 20 分钟 |\n| 9 | [状态续算与历史重算](./状态续算与历史重算.md) | 把每步 4560 束燃耗场导出并写回 SetBurnup，"从第 n 步重算"变成 5 秒 | 官方算例复现 Keff 差 0.0；从 s28 重跑第 29 步逐位一致 |\n| 10 | [方向策略三次证伪](./方向策略三次证伪.md) | v12：棋盘 / 逐次交替 / 混合三种换料方向 | 三种都更差；方向只能用"排热端" |\n| 11 | [从降k到选道](./从降k到选道.md) | v11→v16：先靠降 k 压 PPF（v13/v14/v15），最后发现该换"冷的通道" | v16 固定 k=4，180 步 0 超线，Keff 0.99682→1.00347 |\n| 12 | [多起点与复现性](../换料闭环/多起点.md) | v17：同规则换 8 个随机种子，各跑 180 步 | 5 条 0 超线，3 条 1~2 步微超（峰 1.4102）；s0 与 v16 逐位一致 |\n| 13 | [代理对账](../换料闭环/证据表.md) | 40 个样本，20 维 Ridge 代理 vs DONJON 真算 | Keff 可用（排序正确 85%）；PPF 失效（排序正确 50%） |\n\n### 二、几件事顺带说一句（细节看对应文档）\n\n- 每步固定换 4 根通道，没做"换几根 + 换哪几根"的联合搜索。\n- 代码里的 "restart" 是每步把历史重算一遍，没用 DONJON 的 SAVE / RESTART。\n- 每跑一步会覆盖 `data/Candu6.x2m`，所以先备份。\n- 随机种子：第 8 阶段的旧闭环没固定，重跑序列会变；**本轮 v16/v17 由 `step + SEED×1000` 决定，同种子逐位可复现**（证据表 H1）。\n- Keff 从 0.996 漂到 0.998：目标只奖励高 Keff，没有"偏离 1 就罚"。\n- PPF 有 5 个点超 1.4（Day 280 / 328 / 330 / 348 / 358），最高 1.4214。\n- 三种算法各只跑了一次，PSO 和 GA 谁更好，现在的数据说不准。\n- 代理模型在深燃耗会失真，所以外面套了一层 DONJON 真实校验。\n- `channels_list.txt` 的行序和 `weights.npz` 绑定，清单一换就得重训。\n\n### 三、Material 目录\n\n| 目录 | 内容 |\n| --- | --- |\n| `Material/1.PNG ~ 11.PNG` | 第 1 篇的截图 |\n| `Material/第一次打通/` | 第一批 `.result`、`results*.csv`、log |\n| `Material/pso/` | PSO 首跑输出、临时可视化、收敛图 |\n| `Material/pso与ga单时间步完全体大概/` | PSO / GA 单步 csv 与图 |\n| `Material/pso与ga的对比/` | PSO / GA / DBO 三方：csv、两张图、DONJON 日志 |\n| `Material/多时间步/` | 30 天多步 csv、结果图、对照组截图 |\n| `Material/BP/` | 500 条训练集、`weights.npz`、180 步闭环记录、最终图 |\n\n数据都是当时跑出来的原样，没二次加工。\n\n### 四、当时踩过的坑\n\n1. DONJON 对输入卡格式极挑剔，手写 `.c2m` 各种报错，最后改成 Python 拼整张 x2m。\n2. 基准题里写死了 `ASSERTS`：Keff 不等于 0.9962499 就 Abort，改换料序列必须先注释掉。\n3. 通道名不能自己编，`REFUEL CHAN` 只认算例里的名字，而且只能选装了燃料的通道。\n4. 每次运行只留一个 `Candu6.result`，历史结果得自己写 csv。\n\n### 五、第 9~13 阶段（2026-11）的一句话\n\n- **状态续算**解决了"历史重算"：以前想试另一个动作，必须从第 1 步重放到第 n 步（15 分钟）；现在拿任意一步的快照，5 秒就能试一个动作。这是"每步只真算 3~7 个候选"的前提。\n- **闭环的真正杠杆是选道**。四个版本试的都是"怎么压 PPF"：降 k（v13）→ 扫 k 到 0（v14 崩）→ 加刹车（v15 还是 9 步超）→ 最后发现只要**不挑最热的 4 个通道**，固定换料率就能全线压住，Keff 还更高。\n- **多起点复核**（第 12 篇）：同规则换 8 个随机种子各跑 180 步，5 条全程 0 超线、3 条各 1~2 步微超（最大 1.4102）；同一颗种子重跑则逐字段一致。所以结论写成「高概率可行」，不写成「保证可行」。\n- **代理对账**（第 13 篇）：40 个样本实测，代理在 Keff 上排序正确 85%，**在 PPF 上排序正确率 50%**（等于失效）——所以 PPF 判定一律真算，"代理辅助"这个说法不能拿来当卖点。\n- 代码和 180 步结果在 `../换料闭环/`，跑法见那里的 `README.md`。\n\n### 六、想看"结论是怎么被证明的"去哪\n\n这里放的是**过程记录**（每个阶段干了什么、当时的原始数）。如果想知道每条结论对应哪份数据、怎么自己复核：\n\n- `../换料闭环/证据表.md` —— 结论 → 证据文件 → 一条能照抄的复核命令，覆盖 A1~H2\n- `../换料闭环/复现指南.md` —— 从干净机器到 0/180 的六步，含"官方算例必须复算出 0.9962499"这道门槛\n'),
    ('SOMESTUFFS/状态续算与历史重算.md', None, '# 状态续算：历史重算问题的正式解决\n\n> 这一步是整个"代理 + 真算"路线的前提。没有它，闭环只能一路串行跑到底，不能回溯、不能并行、不能做"同一状态多种动作"的对照。\n\n## 问题是什么\n\nDONJON 每一步的燃耗场，是上一步算出来的，程序里没有"直接从第 n 步开始"的入口。于是：\n\n- 想评价另一种换料方案，必须从第 1 步重放到第 n 步 —— 单个个体 180 步 × 5 s ≈ 15 分钟\n- PSO / GA 一代 50 个个体 ≈ 12 小时，几十代根本不可能\n- 以前的循环只能老实串行累积，想"回到第 n 步换个动作试试"就得从头再跑一遍（这就是所谓"历史重算"）\n\n## 做法\n\n1. 每步把 4560 束的 `BURN-INST` 全量导出：在 deck 尾部追加 4560 条\n   `GREP: FMAP :: GETVAL \'BURN-INST\' i >>BV<< ;` + `ECHO "BVB i " BV ;`\n2. 从 `.result` 里按 `>| BVB <序号> <值>` 把 4560 个值抓回来\n3. 写回 `data/Candu6_proc/SetBurnup.c2m` 的 `INST-BVAL` 段（4560 个值，5 个一行，`%12.5f`）\n4. 下一次运行就从这份 SetBurnup 起算 —— 等价于"从第 n 步继续"\n\n## 验证（两条硬证明）\n\n| 检验 | 做法 | 结果 |\n| --- | --- | --- |\n| 官方算例复现 | 用官方换料段（Q12 / O01 / D15 / M02 全 `+8`，共 3.1 天）跑一遍 | Keff **0.9962499**，与官方 `assertS` 的 9.962499E-01 差 **0.0e+00**；PPF 1.2692 |\n| 断点重跑 | 从第 28 步快照起跑第 29 步的原动作（D12 −8, V06 +8, E09 −8, R14 +8） | Keff 1.0009260 / PPF 1.4289，与连续跑**完全一致** |\n\n## 有什么用\n\n- **闭环能断点续跑**：每步落盘 `states_v16/sNNN.npy`，`ai_loop16.py` 最后一个参数传起始步就能从任意一步接上（元数据里记着上一步的 k 与 PPF）\n- **能做同状态多动作对照**：`probe_zero`（测 k=0~4）、`probe_min`（测 10 种 4 通道组合）都是拿一个快照原地试，每次 5~7 秒\n- **让"每步只真算 3~7 个候选"成立**：这是代理筛选能落地的前提\n\n## 坑\n\n- 带 dump 的单次真算从 5 s 涨到 7 s（4560 条 ECHO 的开销）\n- 不换料那一步（k=0）不能写成两段 `TIME 0.8 DAY` / `TIME 1.2 DAY`，会报 `@TINST: TIME ALREADY SPECIFIED(1)` 且取不到 Keff；必须写成单段 `TIME 2.0 DAY`\n- 每跑一步都会覆盖 `data/Candu6.x2m` 和根目录的 `Candu6.x2m`，别在别的实验进行时跑\n- 索引是"层优先"：第 c 通道第 j 层 = `(c−1) + 380×(j−1)`；正确的读法是 `v.reshape(12,380).T`（早期用 `reshape(380,12)` 读错过，结论全废）\n'),
    ('SOMESTUFFS/方向策略三次证伪.md', None, '# 方向策略：三种方案全部证伪\n\n## 换料方向的含义\n\n`REFUEL CHAN <名> <±8>`：`|8|` 是推入的组件数，符号是**从哪一端推**。\n\n- `+8`：从第 1 层端推入，靠第 12 层端的 8 个旧组件被挤出去（原 1–4 层移到 9–12 层）\n- `−8`：反过来\n\n所以方向决定"排掉哪一端的 8 个组件"，进而决定这个通道的**轴向功率倾斜方向**。\n\n## 试过的三种（v12，各 30~60 步）\n\n| 方案 | 规则 | 结果 |\n| --- | --- | --- |\n| M1 棋盘 | 邻接通道取相反符号（380 通道拆成 190 个 +8 / 190 个 −8，邻居同号对数 = 0） | PPF 均 1.3423（比排热端低 0.027）、峰 1.4184、30 步 1 超；但 **Keff −3.3e-5/步，30 步掉 1.0e-3** → 照此外推 180 步约 0.985，欠临界 |\n| M3 逐次交替 | 同一通道每次换料翻转符号 | 峰 **1.4681**、30 步 3 超（前几步全是 `+8`，首次换料算偶数） |\n| M2 混合 | 按该通道两端燃耗差定阈值 TAU | TAU=0.10 时 `Flips` 全 0，序列与 v11 逐位相同（等于没做）；TAU=0.30 到 60 步峰 **1.4997**、20/60 超线 → 结论收回 |\n\n## 机制（60 步快照实测，正确索引）\n\n| 指标 | 棋盘 / 固定方向 | 排热端 |\n| --- | --- | --- |\n| 全场 \\|A−B\\|（两端燃耗差） | 1966 → 2691（+37%） | 1951 → 1893 |\n| 最高束燃耗 | 9886 → 12262（+26%） | 9886 → 9915 |\n| 与 PPF 的相关系数 | +0.78 / +0.81 | −0.07 / −0.12 |\n\n结论：固定或交替方向会把"轴向越拧越歪"和"堆芯越烧越深"两件事同时推上去，PPF 必然恶化。**方向只能用"排热端"**——每个通道取两端燃耗较高的那一端往外排（`sgn = +8 if A ≥ B else −8`，A/B 分别是层 5–12 / 层 1–8 的均值）。\n\n## 顺带被否掉的选道直觉\n\n- 空间分散（4 通道最小栅格间距）与 PPF 相关 **−0.07**；"相邻"5 步 PPF 均 1.3775，"分散"1.3797，没差别\n- 选道半径（距芯心）与 PPF 相关 −0.012；外围组 1.3802，中心组 1.3873，同样没实用价值\n\n这两条后来被 v16 推翻了另一面：真正有效的不是"分散"，而是"别挑最热的"（见 `从降k到选道.md`）。\n'),
    ('SOMESTUFFS/从降k到选道.md', None, '# 从"降 k"到"选道"：v11 → v16\n\n> 四个版本改的都是同一件事——**每步怎么选动作**。最后发现真正的杠杆是"换哪 4 个通道"，而不是"换几个"。\n\n## 一、结果总表（180 步 = 360 天，全部为真算）\n\n| 版本 | 规则 | 超线 | PPF 均值 | PPF 峰值 | Keff 末 |\n| --- | --- | --- | --- | --- | --- |\n| v11 | 固定 k=4，选最热 4 个，方向排热端 | 17 | 1.3735 | 1.4463 | 1.0033770 |\n| v13 | 加"降 k"阶梯 k4→k3→k2 | 4 | 1.3669 | 1.4159 | 1.0031360 |\n| v14 | 扫 k=3,2,1,0 + 债务补偿 | **崩** | — | — | 0.9186 |\n| v15 | 扫 k 但加"连续降档≤1 步"刹车 | 9 | 1.3703 | 1.4628 | 1.0005650 |\n| **v16** | **固定 k=4，候选池扩到前 30，冷通道也纳入搜索** | **0** | **1.3595** | **1.3992** | **1.0034730** |\n\n## 二、v13 降 k：一度以为找到了\n\nk4 → k3 → k2 逐级降，180 步只剩 4 步超线（122 / 123 / 132 / 133，峰 1.4159）。但四条全在"阶梯耗尽"的位置，说明这条路只是在把问题往后推。\n\n## 三、v14 扫 k 到 0：崩了\n\n- 规则：吃紧时把 k=3,2,1,0 各真算一个，取最优；欠下的换料量"债转"到后面补\n- 实际：不换料那一步 PPF 最低，于是第 22 步起连续 k=0，**125 步里 104 步没换料**\n- Keff：0.9968 → 1.0015（第 20 步）→ **0.9186**\n- 债务滚到 415；补额条件写的是"上一步 PPF ≤ 1.365"，而 PPF 一直在 1.39 以上，条件永远不成立\n\n## 四、v15 加刹车：还是不行，但留下两条硬证据\n\n规则改成"只有上一步 k=4 才允许降档，k=0 最多一步"。结果 9/180，峰 1.4628。\n\n**证据 1：闭环对单步动作是混沌的**\n\n| 步 | v15 | v13 |\n| --- | --- | --- |\n| 49 | 1.3829（两条逐位相同） | 1.3829 |\n| 50 | k=2，1.3989 | k=3，1.3919 |\n| 114 | **1.4361** | 1.3491 |\n| 125 | **1.4628** | 1.3555 |\n\n第 50 步只差 0.007，64 步后差 0.087。所以"某版能不能 0 超线"用历史数据外推是无效的。\n\n**证据 2："少换料"不是刹车，是延迟引信**\n\n| 步 | v15 | v13 |\n| --- | --- | --- |\n| 113 | k=0，1.3943（看着还行） | k=4，1.3471 |\n| 114 | **1.4361** | 1.3491 |\n\n热通道不换，峰只是推到下一步并放大。\n\n## 五、probe_min：换一种问法\n\n同一状态、**固定 4 通道**、只改"选哪 4 个"，各真算一次（每个 6 s）：\n\n| 状态 | 最热 4 | 热 5–8 | 热 9–12 | 热 13–16 |\n| --- | --- | --- | --- | --- |\n| s121（第 122 步前） | 1.4349 | 1.4166 | 1.4247 | **1.3681** |\n| s131（第 132 步前） | 1.4068 | 1.4420 | **1.3603** | 1.3989 |\n\nKeff 只付 1~3e-4，而且都优于"降 k"：\n\n| 做法 | s121 | s131 |\n| --- | --- | --- |\n| 降 k 最优 | k=1 → 1.3853 / 1.0025310 | k=0 → 1.3880 / 1.0026740 |\n| 换冷通道 | 1.3681 / 1.0029150 | 1.3603 / 1.0032230 |\n\n两次的最优组合位置还不一样（一次是 13–16 名，一次是 9–12 名），所以档位不能写死，必须搜索。\n\n## 六、v16：固定换料率 + 选道搜索\n\n规则（全部与步号无关，没有硬编码步号或通道名）：\n\n1. 换料率恒定 4 通道 / 步（2 通道/满功率天，与文献口径一致）\n2. 候选池从"最热前 10"扩到"最热前 30"；组合做 **1400 组均匀抽样**（早期取"前 900 组"会仍然只覆盖最热部，这是 v11~v15 反复超线的根源）\n3. 出场顺序：代理预测最优 → 最热 4 → 冷窗最优（排名 8–26 内）→ 代理第 2..6\n4. 常态真算 3 个；最好者 PPF > 1.385 时扩算到 7 个\n5. 判据：PPF ≤ 1.400 里取 Keff 最高；全部超线则取 PPF 最小并记一条违规\n\n结果：**0/180 超线**；PPF 均 1.3595 / 峰 1.3992（第 77 步）/ 谷 1.2857；Keff 0.9968243 → **1.0034730**（峰 1.0046700）。171 步是常态 3 个候选，9 步扩算到 7 个。\n\n## 七、三条结论\n\n1. **选道优于调量**：三次独立证据（s121、s131、180 步全长），且在 180 步上同时改善两个指标（PPF 均值低 0.017、峰值低 0.047，Keff 反而高）\n2. **单步贪心在这个闭环里是混沌的**：一步 0.007 的差别能在 60 步后放大成 0.09\n3. **"换几个"几乎没用，"换哪个"才是杠杆**\n\n## 八、必须一起说清的边界\n\n- 峰值 1.3992 距硬线 1.400 只剩 **0.0008**。这是"约束下最大化"的正常性质（最优解落在边界上），但意味着没有冗余；19 步在 1.39 以上\n- **该序列 180 步全部满足 PPF ≤ 1.40**；8 条独立种子复核后：5 条也做到 0 超线，3 条各 1~2 步微超（最大 1.4102）。能写「高概率可行」，不能写「方法保证满足」\n- 代理是 **20 维 Ridge 线性回归**，没有神经网络；事后对账（证据表 G1）显示它只在 Keff 上可用（排序正确 85%），**PPF 那一路排序正确率 50%**。所有结论的数值都来自 DONJON 真算，代理不承担任何判定\n- 初始态是官方 Candu6 算例，可复现；起始 Keff 0.99682 本来就低于 1，全程"Keff ≥ 1"不是目标\n- 算量：单次真算 5~7 s；180 步 ≈ 60~75 分钟（约 570 次真算）\n'),
]
APPEND = [("README.md", "## 九、换料闭环", '## 九、换料闭环（v11~v17，本轮主结果）\n\n360 天不停堆换料的逐步闭环：每步 2 天、4 通道 × ±8 组件，硬约束 PPF ≤ 1.40，\n目标 Keff 尽可能高；**每一步的判定都由 DONJON 真算给出**，不靠模型拍板。\n\n- **v16 单条：180 步 0 步超 1.40**，PPF 均 1.3595 / 峰 1.3992，Keff 0.9968243 → 1.0034730，单次约 60~75 分钟\n- **v17 八条独立种子：5 条全程 0 超线**，3 条各 1~2 步微超（最大 1.4102）；同种子重跑逐字段一致\n- 主结果取 s6：PPF 均 1.3640 / 峰 1.3994，Keff 0.9968243 → 1.0035390\n- 入口：[`DONJON/项目总览.md`](./DONJON/项目总览.md) → [`DONJON/换料闭环/复现指南.md`](./DONJON/换料闭环/复现指南.md) → [`DONJON/换料闭环/证据表.md`](./DONJON/换料闭环/证据表.md)\n\n```bash\ncd /mnt/e/Programming/Ubuntu22/Version5.0/Donjon\npython3 -u ai_loop17.py 180 3 4 1.400 1.400 1 1.385 7 6\n```\n\n阶段记录见 `DONJON/SOMESTUFFS/` 第 9~13 篇（状态续算 / 方向证伪 / 从降k到选道 / 多起点 / 代理对账）。\n')]

# ------------------------------------------------------------------ 找仓库
MEMO = ".repo_path"          # 记住上次找到的仓库，下次直接用


def _is_git(p):
    return os.path.isdir(os.path.join(p, ".git"))


def _looks_donjon(p):
    """这个仓库根目录本身就是 DONJON（内容是 SOMESTUFFS/、channels_list.txt 那一层）"""
    return any(os.path.exists(os.path.join(p, x))
               for x in ("SOMESTUFFS", "channels_list.txt", "check_env.py"))


def _is_repo(p):
    return _is_git(p) and (os.path.isdir(os.path.join(p, "DONJON"))
                           or _looks_donjon(p))


def base_dir(repo):
    """文件该放到哪：仓库有 DONJON/ 子目录就放进去，否则仓库根就是 DONJON"""
    return repo if _looks_donjon(repo) and not os.path.isdir(
        os.path.join(repo, "DONJON")) else os.path.join(repo, "DONJON")


def _remote_ok(p):
    try:
        url = subprocess.run(["git", "-C", p, "remote", "get-url", "origin"],
                             capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return False
    return bool(url.strip())


def find_repo(explicit=None):
    import glob

    if explicit:
        p = os.path.abspath(explicit)
        for cand in (p, os.path.join(p, "DONJON"), os.path.dirname(p)):
            if _is_repo(cand):
                return cand
        return None

    # 0) 上次记下的
    if os.path.exists(MEMO):
        p = open(MEMO, encoding="utf-8").read().strip()
        if _is_repo(p):
            return p

    # 1) 从当前目录往上（仓库是祖先或自身）
    d = os.getcwd()
    while True:
        if _is_repo(d):
            return d
        nd = os.path.dirname(d)
        if nd == d:
            break
        d = nd

    # 2) 同盘 + 上级几层，再退到常见位置
    roots = []
    m = re.match(r"(/mnt/[a-z])/", os.getcwd() + "/")
    if m:
        roots.append(m.group(1))
    d = os.getcwd()
    for _ in range(3):
        d = os.path.dirname(d)
        roots.append(d)
    roots += ["/mnt/e", "/mnt/d", "/mnt/c", os.path.expanduser("~")]

    seen = []
    hits = []
    for r in roots:
        if r in seen or not os.path.isdir(r):
            continue
        seen.append(r)
        for depth in range(1, 5):
            for g in glob.glob(os.path.join(r, *(["*"] * depth), ".git")):
                repo = os.path.dirname(g)
                if _is_repo(repo) and _remote_ok(repo) and repo not in hits:
                    hits.append(repo)

    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        print("[!] 找到多个含 DONJON/ 的仓库，请指定一个（把路径带进参数）：")
        for h in hits:
            print("    python3 归档到仓库.py %s" % h)
        sys.exit(1)
    return None


def write_docs(repo):
    n_new = n_up = 0
    for rel, sent, text in DOCS:
        p = os.path.join(base_dir(repo), rel)
        old = open(p, encoding="utf-8").read() if os.path.exists(p) else None
        # 内容一致就跳过；不一致一律覆盖（这些文档由本脚本维护，覆盖是对的）。
        # 早期版本用 sentinel 关键字判断，导致改过口径的 README / 项目总览在已存在时永远不被更新。
        if old == text:
            continue
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w", encoding="utf-8").write(text)
        if old is None:
            n_new += 1
        else:
            n_up += 1
    for rel, head, text in APPEND:
        p = os.path.join(repo, rel)          # 根 README 在仓库根，不在 DONJON/ 里
        if not os.path.exists(p):
            continue
        cur = open(p, encoding="utf-8").read()
        if head in cur:
            # 该小节已存在：从标题起整段替换（它本来就是最后一节）
            new = cur[:cur.index(head)].rstrip() + "\n\n" + text
            if new == cur:
                continue
            open(p, "w", encoding="utf-8").write(new)
            print("   ~ 更新一节：%s" % rel)
        else:
            open(p, "a", encoding="utf-8").write("\n" + text)
            print("   ~ 追加一节：%s" % rel)
    print("\n文档：新增 %d 个，更新 %d 个（复现指南/证据表/总览/三篇阶段记录）"
          % (n_new, n_up))
    if n_up:
        print("   被更新的文档在 git 里会显示为改动，属正常（内容比仓库里的新）")


def run(cmd, cwd):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def main():
    dry = "--dry" in sys.argv
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    src = os.getcwd()

    if not os.path.isdir(os.path.join(src, "data")):
        print("[!] 当前目录没有 data/，确认你在 Donjon 根目录再跑。")
        sys.exit(1)

    repo = find_repo(args[0] if args else None)
    if not repo:
        print("[!] 没自动找到仓库（remote 含 %s）。" % REMOTE_KEY)
        print("    手动指定一次：python3 归档到仓库.py /你的仓库路径")
        sys.exit(1)

    print("源  ：%s" % src)
    print("仓库：%s" % repo)
    print("模式：%s\n" % ("只看不做" if dry else "执行"))
    if not dry:
        try:
            open(MEMO, "w", encoding="utf-8").write(repo)
        except OSError:
            pass
    if not dry and run(["git", "status", "--porcelain"], repo).stdout.strip():
        print("[!] 仓库里有未提交改动，先看清是什么：")
        print(run(["git", "status", "--short"], repo).stdout)
        print("    继续会一起提交。30 秒后继续，Ctrl+C 可中断。")
        import time
        time.sleep(3)

    new, upd, skip, unk = [], [], [], []
    for name in sorted(os.listdir(src)):
        sp = os.path.join(src, name)
        if name in SKIP:
            skip.append((name, SKIP[name])); continue
        if LOG_RE.match(name):
            skip.append((name, "日志/产物")); continue
        sub = MAP.get(name)
        if sub is None:
            if not os.path.isdir(sp):
                unk.append(name)
            continue
        if os.path.isdir(sp):
            skip.append((name, "目录不搬")); continue

        dd = os.path.join(base_dir(repo), sub)
        dp = os.path.join(dd, name)
        existed = os.path.exists(dp)
        if not dry:
            os.makedirs(dd, exist_ok=True)
            if not (existed and os.path.getsize(dp) == os.path.getsize(sp)):
                shutil.copy2(sp, dp)
        (upd if existed else new).append((name, sub))

    print("新增 %d：" % len(new))
    for n, s in new:
        print("   + %-40s -> %s/" % (n, s))
    print("更新 %d：" % len(upd))
    for n, s in upd:
        print("   ~ %-40s -> %s/" % (n, s))
    print("不进 %d 个（本体/日志/废快照），认不出 %d 个。" % (len(skip), len(unk)))
    if unk:
        print("   认不出的没动：%s" % ", ".join(unk))

    if dry:
        return

    gi = os.path.join(repo, ".gitignore")
    cur = open(gi, encoding="utf-8").read() if os.path.exists(gi) else ""
    if "# DONJON 本体" in cur and "states_v17_s*/" not in cur:
        open(gi, "a", encoding="utf-8").write("\nstates_v17_s*/\n")
        print("\n已补 .gitignore：states_v17_s*/")
    if "# DONJON 本体" not in cur:
        open(gi, "w", encoding="utf-8").write(GITIGNORE)
        print("\n已写 .gitignore")

    write_docs(repo)

    run(["git", "add", "-A"], repo)
    st = run(["git", "status", "--short"], repo).stdout
    if not st.strip():
        print("\n仓库没有变化，不用提交。")
        return
    n_files = len([l for l in st.split("\n") if l.strip()])
    msg = ("换料闭环归档：%d 个文件（v16 结果、图、探针、工具、记录）" % n_files)
    c = run(["git", "-c", "user.name=doubao", "-c", "user.email=doubao@local",
             "commit", "-q", "-m", msg], repo)
    if c.returncode != 0:
        print("[!] 提交失败：\n%s" % c.stderr)
        sys.exit(1)
    print("已提交：%s" % run(["git", "log", "--oneline", "-1"], repo).stdout.strip())

    p = run(["git", "push"], repo)
    if p.returncode == 0:
        print("已推送到 GitHub。")
    else:
        print("\n[!] 推送没成功（多半是本机没配凭证）。在你的仓库里手动跑一次：")
        print("    cd %s && git push" % repo)


if __name__ == "__main__":
    main()
#（注：内容由AI生成）
