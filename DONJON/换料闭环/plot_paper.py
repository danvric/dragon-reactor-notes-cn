#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""plot_paper.py —— 出论文用的 4 张图（300 dpi，中文字体，双栏宽 16 cm）。

在 Donjon 根目录跑：
    python plot_paper.py
    python plot_paper.py D:/某目录          # 指定根目录
产物（写在当前目录的 高清图/ 子目录里）：
    fig2_keff.png       k_eff 随时间（v11 / v13 / v16 / 旧闭环）
    fig3_ppf.png        PPF 随时间，1.40 虚线，v11 越线点标红叉
    fig4_ppf_hist.png   v11 与 v16 的 PPF 分布
    fig5_multistart.png 8 条种子的 PPF 与 k_eff
    table2.md           方案对照表（直接贴进论文）

只读 CSV，不需要 DONJON，也不需要 numpy。缺哪个文件就自动跳过并在屏幕说明。
"""
import csv
import glob
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MultipleLocator

# ---------- 中文与期刊样式 ----------
plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "Noto Sans CJK SC",
                                   "WenQuanYi Zen Hei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False
plt.rcParams.update({
    "font.size": 9,
    "axes.linewidth": 0.8,
    "xtick.direction": "in",
    "ytick.direction": "in",
    "legend.frameon": False,
})

CAP = 1.400
DPI = 300
W = 6.3          # 16 cm

# 论文里只用这四条：v11（对照）、v13（降 k）、v16（本文）、旧闭环（第 8 阶段）
SCHEMES = [
    ("v16 本文",   "ai_loop16_v16.csv",                        "存档/ai_loop11_v11.csv", 0),
]


def find(root, *cands):
    for c in cands:
        p = os.path.join(root, c)
        if os.path.exists(p):
            return p
    b = os.path.basename(cands[0])
    hits = glob.glob(os.path.join(root, "**", b), recursive=True)
    return hits[0] if hits else None


def load(p):
    r = list(csv.DictReader(open(p, encoding="utf-8-sig")))
    day = [float(x["Day"]) for x in r]
    keff = [float(x["Real_Keff"]) for x in r]
    ppf = [float(x["Real_PPF"]) for x in r]
    return day, keff, ppf


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    out = os.path.join(root, "高清图")
    os.makedirs(out, exist_ok=True)

    want = [
        ("v16（本文）", "ai_loop16_v16.csv",            ["", "存档"]),
        ("v11",        "ai_loop11_v11.csv",             ["存档", ""]),
        ("v13",        "ai_loop13_v13.csv",             ["存档", ""]),
        ("旧闭环",      "optimization_history_closedloop.csv",
         ["SOMESTUFFS/Material/BP", "../SOMESTUFFS/Material/BP", ""]),
    ]
    data = []
    for name, fn, subs in want:
        p = find(root, *[os.path.join(s, fn) if s else fn for s in subs])
        if not p:
            print("缺 %s，跳过" % fn)
            continue
        try:
            d, k, q = load(p)
        except Exception as e:
            print("读不了 %s（%s），跳过" % (p, e))
            continue
        data.append((name, d, k, q))
        print("读入 %-10s %s（%d 行）" % (name, os.path.relpath(p, root), len(d)))

    if not data:
        sys.exit("一个 CSV 都没找到，确认在 Donjon 根目录运行")

    # ---------- 表 2 ----------
    rows = ["| 方案 | 步数 | k_eff 起 | k_eff 末 | PPF 均值 | PPF 峰 | 越线步 |",
            "| --- | --- | --- | --- | --- | --- | --- |"]
    for name, d, k, q in data:
        v = sum(1 for x in q if x > CAP)
        rows.append("| %s | %d | %.7f | %.7f | %.4f | %.4f | %d |"
                    % (name, len(d), k[0], k[-1], sum(q) / len(q), max(q), v))
    open(os.path.join(out, "table2.md"), "w", encoding="utf-8").write("\n".join(rows) + "\n")
    print("\n" + "\n".join(rows))

    # ---------- 图 2：k_eff ----------
    fig, ax = plt.subplots(figsize=(W, 3.4))
    for name, d, k, q in data:
        ax.plot(d, k, lw=1.1, label=name)
    ax.set_xlabel("时间 / d")
    ax.set_ylabel(r"$k_{\mathrm{eff}}$")
    ax.set_xlim(0, max(max(x[1]) for x in data) + 4)
    ax.xaxis.set_major_locator(MultipleLocator(60))
    ax.grid(alpha=0.3, lw=0.6)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=4,
              fontsize=8, handlelength=1.4, columnspacing=1.2)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig2_keff.png"), dpi=DPI)
    plt.close(fig)

    # ---------- 图 3：PPF ----------
    fig, ax = plt.subplots(figsize=(W, 3.4))
    for name, d, k, q in data:
        line, = ax.plot(d, q, lw=1.0, label=name)
        bad = [(x, y) for x, y in zip(d, q) if y > CAP]
        if bad:
            ax.scatter([b[0] for b in bad], [b[1] for b in bad],
                       marker="x", s=26, lw=0.9, color=line.get_color(), zorder=5)
    ax.axhline(CAP, ls="--", lw=1.0, color="k")
    ax.text(4, CAP + 0.006, "上限 1.40", fontsize=8)
    ax.set_xlabel("时间 / d")
    ax.set_ylabel("PPF")
    ax.set_xlim(0, max(max(x[1]) for x in data) + 4)
    ax.xaxis.set_major_locator(MultipleLocator(60))
    ax.grid(alpha=0.3, lw=0.6)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=4,
              fontsize=8, handlelength=1.4, columnspacing=1.2)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig3_ppf.png"), dpi=DPI)
    plt.close(fig)

    # ---------- 图 4：PPF 分布（只画 v11 与 v16）----------
    sel = [x for x in data if x[0] in ("v11", "v16（本文）")] or data[:1]
    fig, ax = plt.subplots(figsize=(4.6, 3.2))
    bins = [1.25 + i * 0.01 for i in range(26)]
    for name, d, k, q in sel:
        ax.hist(q, bins=bins, histtype="step", lw=1.1, label=name)
    ax.axvline(CAP, ls="--", lw=1.0, color="k")
    ax.set_xlabel("PPF")
    ax.set_ylabel("步数")
    ax.grid(alpha=0.3, lw=0.6)
    ax.legend(loc="upper left", fontsize=8, handlelength=1.6)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig4_ppf_hist.png"), dpi=DPI)
    plt.close(fig)

    # ---------- 图 5：8 条种子 ----------
    seeds = sorted(glob.glob(os.path.join(root, "ai_loop17_s*.csv")),
                   key=lambda p: int(os.path.basename(p).rsplit("_s", 1)[1].split(".")[0]))
    if seeds:
        fig, axs = plt.subplots(1, 2, figsize=(W, 3.2), sharex=True)
        handles = []
        over = []
        for p in seeds:
            tag = os.path.basename(p).replace("ai_loop17_s", "s").replace(".csv", "")
            d, k, q = load(p)
            ln, = axs[0].plot(d, q, lw=0.7, label=tag)
            handles.append(ln)
            bad = [(x, y) for x, y in zip(d, q) if y > CAP]
            if bad:
                axs[0].scatter([b[0] for b in bad], [b[1] for b in bad],
                               s=14, color=ln.get_color(), zorder=5, edgecolors="none",
                               marker="o", alpha=0.85)
                over.append((tag, bad))
            axs[1].plot(d, k, lw=0.7, color=ln.get_color())
        axs[0].axhline(CAP, ls="--", lw=1.0, color="k")
        axs[0].set_ylabel("PPF")
        axs[1].set_ylabel(r"$k_{\mathrm{eff}}$")
        for a in axs:
            a.set_xlabel("时间 / d")
            a.xaxis.set_major_locator(MultipleLocator(60))
            a.grid(alpha=0.3, lw=0.6)
        fig.legend(handles, [h.get_label() for h in handles],
                   loc="lower center", bbox_to_anchor=(0.5, 0.94), ncol=8,
                   fontsize=7.5, handlelength=1.1, columnspacing=1.0, frameon=False)
        fig.tight_layout(rect=[0, 0, 1, 0.885])
        fig.savefig(os.path.join(out, "fig5_multistart.png"), dpi=DPI)
        plt.close(fig)
        print("\n越线情况：%s" % ("；".join("%s %s" % (t, ",".join("%d" % b[0] for b in bad))
                                          for t, bad in over) or "全部不越线"))
    else:
        print("没找到 ai_loop17_s*.csv，跳过图 5")

    print("\n已输出到 %s：" % out)
    for f in sorted(os.listdir(out)):
        print("  %-24s %6.1f KB" % (f, os.path.getsize(os.path.join(out, f)) / 1024))


if __name__ == "__main__":
    main()
#（注：内容由AI生成）
