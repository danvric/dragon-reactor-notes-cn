#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""plot_loops.py —— 把各版换料 CSV 画成对比图（自己运行，出 PNG）。

用法：python3 plot_loops.py [目录]      默认当前目录
读入：当前目录下所有 ai_loop*.csv（按文件名自动识别方案名）
      外加第 8 阶段旧闭环 optimization_history_closedloop.csv（若存在）
输出：fig1_keff.png（Keff vs 天数）
      fig2_ppf.png （PPF vs 天数，含 1.40 红线，违规点标红 X）
      fig3_ppf_hist.png（PPF 分布直方图，画红线）
      summary.txt（每个方案的数值汇总表，纯文本）
      table.md（同一张表的 Markdown 版，可直接粘进论文）
"""
import csv, glob, os, sys
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

DIRP = sys.argv[1] if len(sys.argv) > 1 else "."
PPF_CAP = 1.40

LABEL = {
    "ai_loop11_v11.csv": "v11  burnup-dir, k=4",
    "ai_loop12_v12_m0.csv": "v12 M0  = v11 policy (hot-end)",
    "ai_loop13_v13.csv": "v13  adaptive k (ladder k4->k3)",
    "ai_loop14_v14.csv": "v14  k-scan k4..k0 + debt repay",
    "ai_loop12_v12_m1.csv": "v12 M1  checkerboard",
    "ai_loop12_v12_m3.csv": "v12 M3  temporal alt.",
    "ai_loop12_v12_m2_t010.csv": "v12 M2  TAU=0.10",
    "ai_loop12_v12_m2_t030.csv": "v12 M2  TAU=0.30",
    "ai_loop15_v15.csv": "v15  k-scan + brake (failed)",
    "ai_loop16_v16.csv": "v16  fixed k=4, cool-channel search (FINAL)",
    "optimization_history_closedloop.csv": "stage-8 closed loop (old BP proxy)",
}

OLD_NAME = "optimization_history_closedloop.csv"


def load(p):
    R = list(csv.DictReader(open(p, encoding="utf-8-sig")))
    day = np.array([float(r["Day"]) for r in R])
    k   = np.array([float(r["Real_Keff"]) for r in R])
    p_  = np.array([float(r["Real_PPF"]) for r in R])
    return day, k, p_


series = []
for p in sorted(glob.glob(os.path.join(DIRP, "ai_loop*.csv"))):
    b = os.path.basename(p)
    try:
        day, k, p_ = load(p)
    except Exception as e:
        print("跳过 %s（%s）" % (b, e)); continue
    series.append((LABEL.get(b, b), day, k, p_))

for sub in ("", "SOMESTUFFS/Material/BP", "../SOMESTUFFS/Material/BP"):
    p = os.path.join(DIRP, sub, OLD_NAME)
    if os.path.exists(p):
        try:
            day, k, p_ = load(p)
            series.append((LABEL[OLD_NAME], day, k, p_))
            print("已加入对照：%s" % p)
        except Exception as e:
            print("旧闭环读不了（%s）" % e)
        break

if not series:
    print("没找到 ai_loop*.csv，请在 Donjon 根目录运行，或传入目录参数")
    sys.exit(1)

lines = ["%-44s %6s %10s %10s %10s %8s %8s %6s"
         % ("scheme", "steps", "Keff_start", "Keff_end", "dKeff/step", "PPF_avg", "PPF_max", "viol")]
md = ["| 方案 | 步数 | Keff 起 | Keff 末 | 每步 ΔKeff | PPF 均值 | PPF 峰 | 超线步 |",
      "| --- | --- | --- | --- | --- | --- | --- | --- |"]
for nm, day, k, p_ in series:
    d = (k[-1] - k[0]) / len(k)
    v = int((p_ > PPF_CAP).sum())
    lines.append("%-44s %6d %10.7f %10.7f %+10.1e %8.4f %8.4f %6d"
                 % (nm, len(k), k[0], k[-1], d, p_.mean(), p_.max(), v))
    md.append("| %s | %d | %.7f | %.7f | %+.1e | %.4f | %.4f | %d |"
              % (nm, len(k), k[0], k[-1], d, p_.mean(), p_.max(), v))
txt = "\n".join(lines)
print(txt)
open(os.path.join(DIRP, "summary.txt"), "w", encoding="utf-8").write(txt + "\n")
open(os.path.join(DIRP, "table.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")

# ---- 图1：Keff
fig, ax = plt.subplots(figsize=(11, 5))
for nm, day, k, p_ in series:
    ax.plot(day, k, lw=1.4, label=nm+("  (%.4f->%.4f)" % (k[0], k[-1])))
ax.set_xlabel("Day"); ax.set_ylabel("k_eff"); ax.set_title("k_eff vs time (all schemes)")
ax.grid(alpha=.3); ax.legend(fontsize=8, loc="best")
fig.tight_layout(); fig.savefig(os.path.join(DIRP, "fig1_keff.png"), dpi=150)

# ---- 图2：PPF
fig, ax = plt.subplots(figsize=(11, 5))
for nm, day, k, p_ in series:
    ax.plot(day, p_, lw=1.2, label=nm)
    bad = p_ > PPF_CAP
    if bad.any():
        ax.scatter(day[bad], p_[bad], marker="x", s=46, color="red", zorder=5)
ax.axhline(PPF_CAP, ls="--", lw=1.6, color="k")
ax.text(day[0], PPF_CAP + 0.004, "limit 1.40", fontsize=9)
ax.set_xlabel("Day"); ax.set_ylabel("PPF  (max/avg bundle power)")
ax.set_title("PPF vs time (red X = violation)")
ax.grid(alpha=.3); ax.legend(fontsize=7, loc="lower right")
fig.tight_layout(); fig.savefig(os.path.join(DIRP, "fig2_ppf.png"), dpi=150)

# ---- 图3：PPF 直方图
fig, ax = plt.subplots(figsize=(8, 4.5))
bins = np.arange(1.25, 1.50, 0.01)
for nm, day, k, p_ in series:
    ax.hist(p_, bins=bins, histtype="step", lw=1.4, label=nm)
ax.axvline(PPF_CAP, ls="--", lw=1.6, color="k")
ax.set_xlabel("PPF"); ax.set_ylabel("count (steps)")
ax.set_title("PPF distribution per scheme")
ax.grid(alpha=.3); ax.legend(fontsize=7)
fig.tight_layout(); fig.savefig(os.path.join(DIRP, "fig3_ppf_hist.png"), dpi=150)

print("\n已输出 fig1_keff.png / fig2_ppf.png / fig3_ppf_hist.png / summary.txt / table.md")
#（注：内容由AI生成）
