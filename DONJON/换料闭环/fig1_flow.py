#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fig1_flow.py —— 论文图 1：逐步滚动换料闭环的流程框图（300 dpi）。

用法（任意目录，不需要数据）：
    python fig1_flow.py            # 产物：fig1_flow.png
    python fig1_flow.py D:/某目录

产物：fig1_flow.png（4×6.4 in，300 dpi，竖版单栏）
"""
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Polygon

plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "Noto Sans CJK SC",
                                   "WenQuanYi Zen Hei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

OUTDIR = sys.argv[1] if len(sys.argv) > 1 else "."
os.makedirs(OUTDIR, exist_ok=True)
OUT = os.path.join(OUTDIR, "fig1_flow.png")

BOXES = [
    ("初始态：官方 CANDU-6 算例\n（k_eff = 0.9962499，PPF = 1.2692）", "data"),
    ("第 t 步：读入堆芯状态\n（4560 束燃耗 BURN-INST）", "proc"),
    ("构建候选集 C（最多 1400 组 4 通道组合）\n最热 4 通道 ／ 冷通道窗（排名 8–26）\n／ 代理排序前 6 组", "key"),
    ("代理模型排序\n（20 维 Ridge 线性回归，只排序、不判定）", "proc"),
    ("DONJON 真实计算 3 个候选\n（最好者 PPF > 1.385 时扩算至 7 个）", "proc"),
    ("取 PPF ≤ 1.40 中 k_eff 最高者\n作为第 t 步动作", "key"),
    ("写回燃耗状态（SetBurnup.c2m）\n进入第 t + 1 步", "proc"),
    ("t = 180 ？", "dec"),
    ("输出 180 步换料序列\n0 步越线；PPF 均 1.3595、峰 1.3992", "data"),
]

COLOR = {
    "data": ("#eef3fa", "#31527d"),
    "proc": ("#ffffff", "#3c4043"),
    "key": ("#fdf1e3", "#9c5518"),
    "dec": ("#f4f4f4", "#3c4043"),
}


def main():
    fig, ax = plt.subplots(figsize=(4.0, 6.7))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 100)
    ax.axis("off")

    y = 98.5
    gap = 2.6
    geo = []
    for txt, kind in BOXES:
        h = 11.0 if kind == "dec" else (9.2 if txt.count("\n") >= 2 else 7.6)
        cy = y - h / 2
        geo.append((cy, h, txt, kind))
        y -= h + gap

    for i, (cy, h, txt, kind) in enumerate(geo):
        fc, ec = COLOR[kind]
        if kind == "dec":
            ax.add_patch(Polygon([[5, cy + h / 2], [9.2, cy], [5, cy - h / 2], [0.8, cy]],
                                 closed=True, fc=fc, ec=ec, lw=1.0))
            ax.text(5, cy, txt, ha="center", va="center", fontsize=9)
        else:
            ax.add_patch(FancyBboxPatch((0.9, cy - h / 2), 8.2, h,
                                        boxstyle="round,pad=0.02,rounding_size=0.35",
                                        fc=fc, ec=ec, lw=1.0))
            ax.text(5, cy, txt, ha="center", va="center", fontsize=8, linespacing=1.45)

    # 主干箭头
    for i in range(len(geo) - 1):
        cy1, h1 = geo[i][0], geo[i][1]
        cy2, h2 = geo[i + 1][0], geo[i + 1][1]
        y1 = cy1 - h1 / 2
        y2 = cy2 + h2 / 2
        ax.annotate("", xy=(5, y2 + 0.1), xytext=(5, y1 - 0.1),
                    arrowprops=dict(arrowstyle="-|>", lw=1.1, color="0.25",
                                    shrinkA=0, shrinkB=0))

    # 「否」回路：判断框右侧 → 第 2 个框右侧
    dec = geo[7]
    b2 = geo[1]
    x_right = 9.55
    ax.annotate("", xy=(x_right + 0.42, b2[0]), xytext=(x_right + 0.42, dec[0]),
                arrowprops=dict(arrowstyle="-|>", lw=1.0, color="0.35"))
    ax.plot([9.2, x_right + 0.42], [dec[0], dec[0]], lw=1.0, color="0.35")
    ax.plot([x_right + 0.42, 9.1], [b2[0], b2[0]], lw=1.0, color="0.35")
    ax.text(9.80, (b2[0] + dec[0]) / 2, "否  t ← t + 1", fontsize=7.5,
            rotation=90, ha="center", va="center", color="0.3")

    # 「是」标注
    ax.text(5.5, dec[0] - dec[1] / 2 - 1.15, "是", fontsize=8, color="0.3")

    # 右侧注记
    ax.text(0.95, 2.2, "单步真算 5~7 s；180 步全程 60~75 min（约 570 次真算）",
            fontsize=7.5, color="0.35", ha="left")

    fig.tight_layout(pad=0.4)
    fig.savefig(OUT, dpi=300)
    print("已输出 %s（%.0f KB）" % (OUT, os.path.getsize(OUT) / 1024))


if __name__ == "__main__":
    main()
#（注：内容由AI生成）
