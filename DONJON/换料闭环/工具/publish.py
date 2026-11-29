#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""publish.py —— 把状态续算的脚本/结果整理进仓库 DONJON/状态续算/，并提交推送。
只复制，不移动；不碰运行环境本身的任何文件。"""
import os, shutil, subprocess, sys

RUN = os.getcwd()
CAND = ["/mnt/e/大學四年/科研/DRAGON/learn/RefactorDRAGONIGE335",
        "/mnt/e/大学四年/科研/DRAGON/learn/RefactorDRAGONIGE335"]

REPO = None
for c in CAND:
    if os.path.isdir(c):
        REPO = c
        break
if len(sys.argv) > 1:
    REPO = sys.argv[1]
if not REPO:
    sys.exit("没找到仓库目录，请把路径作为参数传入：python3 publish.py /mnt/e/.../RefactorDRAGONIGE335")

DST = os.path.join(REPO, "DONJON", "状态续算")
RES = os.path.join(DST, "结果")
os.makedirs(RES, exist_ok=True)

SCRIPTS = ["dump2.py", "verify_restart.py", "loop5.py", "replay_csv.py",
           "check_bug.py", "scan_k.py", "baseline30.py", "collect_data.py", "tidy.py"]
DATA = [("step1_burnup.txt", RES), ("step1_bundpw.txt", RES),
        ("honest_greedy_baseline.csv", RES), ("honest_traj.jsonl", RES),
        ("samples.csv", RES), ("states.npz", RES), ("traj4.csv", RES),
        ("SetBurnup_orig.c2m", DST)]

copied = []
for f in SCRIPTS:
    p = os.path.join(RUN, f)
    if os.path.exists(p):
        shutil.copy(p, os.path.join(DST, f)); copied.append(f)
    else:
        print("缺失（跳过）:", f)
for f, d in DATA:
    p = os.path.join(RUN, f)
    if os.path.exists(p):
        shutil.copy(p, os.path.join(d, f)); copied.append(f)

README = """# 状态续算（state transfer）—— 解决“历史重算导致每步越来越慢”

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

## 已验证结论
- 两步等价：同一 deck 连跑两步 vs 写回状态后续算第二步，**Keff 与 PPF 完全一致（Δ=0）**。
- 五步等价：Keff/PPF 一致，4560 个燃耗最大偏差 **0.01 MWd/t**，每步 6.6~7.2 秒。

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
"""

open(os.path.join(DST, "README.md"), "w").write(README)
print("已写入", os.path.join(DST, "README.md"))
print("复制 %d 个文件到 %s" % (len(copied), DST))

gi = os.path.join(REPO, ".gitignore")
old = open(gi).read() if os.path.exists(gi) else ""
extra = "".join(x for x in ["DONJON/状态续算/结果/*.npz\n"] if x not in old)
if extra:
    open(gi, "a").write(extra)

print("\n=== git ===")
for cmd in (["git", "-C", REPO, "add", "-A"],
            ["git", "-C", REPO, "commit", "-m", "状态续算：每步恒定7秒；证明旧历史重放公式错误；诚实基线与训练集采集"],
            ["git", "-C", REPO, "push"]):
    r = subprocess.run(cmd, capture_output=True, text=True)
    print("$", " ".join(cmd[:3]), "->", r.returncode)
    out = (r.stdout + r.stderr).strip()
    if out:
        print(out[-900:])
