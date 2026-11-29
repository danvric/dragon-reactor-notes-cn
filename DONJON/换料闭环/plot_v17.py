#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""plot_v17.py —— 8 条多起点序列的对照图（只读 ai_loop17_s*.csv，不需要 DONJON）。

用法（在 Donjon 根目录，Windows 的 python 也行）：
    python plot_v17.py
    python plot_v17.py fig5_multistart.png

左：PPF vs 天数，8 条细线叠画，1.40 红线，越线的点标红点
右：Keff vs 天数，8 条细线
屏幕同时打印每条的超线步数与峰值。
"""
import csv
import glob
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

OVER = 1.400


def load(path):
    r = list(csv.DictReader(open(path, encoding="utf-8")))
    day = [int(x["Day"]) for x in r]
    keff = [float(x["Real_Keff"]) for x in r]
    ppf = [float(x["Real_PPF"]) for x in r]
    return day, keff, ppf


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "fig5_multistart.png"
    files = sorted(glob.glob("ai_loop17_s*.csv"),
                   key=lambda p: int(p.rsplit("_s", 1)[1].split(".")[0]))
    if not files:
        sys.exit("没有找到 ai_loop17_s*.csv，请在 Donjon 根目录运行")

    fig, axs = plt.subplots(1, 2, figsize=(11.5, 4.6))
    print("%-16s %5s %7s %7s %8s %10s" % ("文件", "越线", "PPF均", "PPF峰", "Keff末", "越线步"))
    for f in files:
        day, keff, ppf = load(f)
        tag = f.replace("ai_loop17_s", "s").replace(".csv", "")
        axs[0].plot(day, ppf, lw=1, label=tag)
        bad = [(d, p) for d, p in zip(day, ppf) if p > OVER]
        if bad:
            axs[0].scatter([b[0] for b in bad], [b[1] for b in bad], s=34,
                           color="crimson", zorder=5, edgecolors="none")
        axs[1].plot(day, keff, lw=1, label=tag)
        print("%-16s %5s %7.4f %7.4f %8.6f %10s"
              % (f, "%d" % len(bad), sum(ppf) / len(ppf), max(ppf), keff[-1],
                 ",".join("%d" % b[0] for b in bad) or "-"))

    axs[0].axhline(OVER, color="crimson", ls="--", lw=1.2)
    axs[0].set_xlabel("Day")
    axs[0].set_ylabel("PPF")
    axs[0].set_title("PPF, 8 seeds (red dots = over 1.40)")
    axs[0].grid(alpha=.3)
    axs[0].legend(fontsize=8, ncol=2)

    axs[1].set_xlabel("Day")
    axs[1].set_ylabel("k$_{eff}$")
    axs[1].set_title("k$_{eff}$, 8 seeds")
    axs[1].grid(alpha=.3)

    fig.tight_layout()
    fig.savefig(out, dpi=150)
    print("\n已输出 %s" % out)


if __name__ == "__main__":
    main()
#（注：内容由AI生成）
