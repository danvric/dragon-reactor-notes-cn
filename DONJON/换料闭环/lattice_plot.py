#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lattice_plot.py —— 堆芯布置图：380 通道在 22×22 栅格上的位置 + 本次换料序列的通道使用情况。

用法（在 Donjon 根目录）：
    python3 lattice_plot.py                     # 读 ai_loop16_v16.csv
    python3 lattice_plot.py 77                  # 左图不变，右图换成第 77 步
    python3 lattice_plot.py 77 我的.csv

产出：fig4_lattice.png（左：180 步里各通道被换的次数；右：某一步的 4 个通道与方向）

栅格约定：字母 A~W（去 I）为行、数字 01~22 为列，22×22 = 484 格，空 104，实 380。
"""
import csv
import json
import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import RegularPolygon

STEP = int(sys.argv[1]) if len(sys.argv) > 1 else 77
CSVP = sys.argv[2] if len(sys.argv) > 2 else "ai_loop16_v16.csv"

LET = [c for c in "ABCDEFGHIJKLMNOPQRSTUVW" if c != "I"]   # 22 个


def rc(name):
    """通道名 -> (行, 列)，都从 0 起"""
    return LET.index(name[0]), int(name[1:]) - 1


def main():
    if not os.path.exists(CSVP):
        print("找不到 %s，请在 Donjon 根目录运行" % CSVP); sys.exit(1)

    rows = list(csv.DictReader(open(CSVP, encoding="utf-8-sig")))

    # 名字清单：优先 channel_geom.json，其次 channels_list.txt
    names = None
    for p in ("channel_geom.json", "channels_list.txt"):
        if os.path.exists(p):
            if p.endswith(".json"):
                names = json.load(open(p))["names"]
            else:
                names = [l.strip() for l in open(p) if l.strip()]
            break
    if not names:
        print("找不到 channel_geom.json / channels_list.txt"); sys.exit(1)

    cnt = {n: 0 for n in names}
    for r in rows:
        for n in r["Channels"].replace("[", "").replace("]", "").replace("'", "").split(","):
            n = n.strip()
            if n in cnt:
                cnt[n] += 1

    target = next((r for r in rows if int(r["Step"]) == STEP), rows[-1])

    fig, axs = plt.subplots(1, 2, figsize=(13.5, 6.6))

    # ---------- 左：使用次数 ----------
    ax = axs[0]
    vmax = max(cnt.values()) or 1
    for n in names:
        i, j = rc(n)
        # 六边形看着更像堆芯，但 22×22 方格更清楚；这里用方格
        c = plt.cm.YlOrRd(cnt[n] / vmax) if cnt[n] else (0.93, 0.93, 0.93, 0.9)
        ax.add_patch(plt.Rectangle((j, len(LET) - 1 - i), 1, 1,
                                   facecolor=c, edgecolor="white", lw=.4))
        ax.text(j + .5, len(LET) - 1 - i + .5, n, ha="center", va="center",
                fontsize=4.2, color="black" if cnt[n] / vmax < .55 else "white")
    ax.set_xlim(0, 22); ax.set_ylim(0, 22); ax.set_aspect("equal")
    ax.set_xticks([]); ax.set_yticks([])
    ax.set_title("channel usage over 180 steps  (max %d)" % vmax, fontsize=10)
    sm = plt.cm.ScalarMappable(cmap="YlOrRd", norm=plt.Normalize(0, vmax))
    fig.colorbar(sm, ax=ax, fraction=.035, pad=.02, label="times refuelled")

    # ---------- 右：某一步 ----------
    ax = axs[1]
    chans = [c.strip().strip("'") for c in
             target["Channels"].replace("[", "").replace("]", "").split(",")]
    dirs = target["Dirs"].split()
    for n in names:
        i, j = rc(n)
        ax.add_patch(plt.Rectangle((j, len(LET) - 1 - i), 1, 1,
                                   facecolor="#efefef", edgecolor="#cccccc", lw=.5))
        ax.text(j + .5, len(LET) - 1 - i + .5, n, ha="center", va="center",
                fontsize=3.0, color="#999999")
    for n, d in zip(chans, dirs):
        i, j = rc(n)
        y = len(LET) - 1 - i
        col = "#c0392b" if d.strip().startswith("+") else "#2471a3"
        ax.add_patch(plt.Rectangle((j, y), 1, 1, facecolor=col, alpha=.85,
                                   edgecolor="k", lw=.8))
        ax.text(j + .5, y + .5, n, ha="center", va="center", fontsize=6,
                color="white", weight="bold")
    ax.set_xlim(0, 22); ax.set_ylim(0, 22); ax.set_aspect("equal")
    ax.set_xticks([]); ax.set_yticks([])
    ax.set_title("step %s (day %s)   red = +8, blue = -8"
                 % (target["Step"], target["Day"]), fontsize=10)

    fig.suptitle("CANDU-6 fuel channel lattice (380 channels of 484 cells)", fontsize=11)
    fig.tight_layout()
    fig.savefig("fig4_lattice.png", dpi=180)
    print("已输出 fig4_lattice.png（左：180 步使用次数；右：第 %s 步）" % target["Step"])
    top = sorted(cnt.items(), key=lambda x: -x[1])[:10]
    print("最常被换的 10 个通道：" + "  ".join("%s:%d" % t for t in top))


if __name__ == "__main__":
    main()
#（注：内容由AI生成）
