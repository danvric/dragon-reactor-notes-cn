#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""plot_proxy.py —— 只读 proxy_check.csv，画代理 vs DONJON 真算的散点。

与 proxy_check.py 完全解耦：不需要 DONJON、不需要 numpy，只需要 matplotlib。
WSL 里没装 matplotlib 就在 Windows 的 python 里跑：

    python plot_proxy.py
    python plot_proxy.py proxy_check.csv fig_proxy.png

产出 fig_proxy.png（150 dpi），屏幕打印 MAE、相关系数、同状态内排序正确率。
"""
import csv
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def load(path):
    rows = [r for r in csv.DictReader(open(path, encoding="utf-8"))]
    need = ("proxy_Keff", "real_Keff", "proxy_PPF", "real_PPF")
    for k in need:
        if k not in rows[0]:
            sys.exit("CSV 里缺少列 %s" % k)
    f = lambda k: [float(r[k]) for r in rows if r[k] not in ("", None)]
    return rows, f("proxy_Keff"), f("real_Keff"), f("proxy_PPF"), f("real_PPF")


def mae(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def pair_rank(rows, ka, kb):
    """同一步内两个动作，代理给的先后顺序与真算是否一致"""
    steps = sorted({r["step"] for r in rows})
    ok = tot = 0
    for s in steps:
        g = [r for r in rows if r["step"] == s]
        if len(g) != 2:
            continue
        a, b = g
        dp = float(a[ka]) - float(b[ka])
        dr = float(a[kb]) - float(b[kb])
        tot += 1
        if (dp > 0) == (dr > 0):
            ok += 1
    return ok, tot


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "proxy_check.csv"
    out = sys.argv[2] if len(sys.argv) > 2 else "fig_proxy.png"
    rows, pk, rk, pp, rp = load(path)

    mk, mp = mae(pk, rk), mae(pp, rp)
    ck = sum((x - sum(pk) / len(pk)) * (y - sum(rk) / len(rk)) for x, y in zip(pk, rk))
    ck /= (sum((x - sum(pk) / len(pk)) ** 2 for x in pk) ** .5
           * sum((y - sum(rk) / len(rk)) ** 2 for y in rk) ** .5)
    cp = sum((x - sum(pp) / len(pp)) * (y - sum(rp) / len(rp)) for x, y in zip(pp, rp))
    cp /= (sum((x - sum(pp) / len(pp)) ** 2 for x in pp) ** .5
           * sum((y - sum(rp) / len(rp)) ** 2 for y in rp) ** .5)
    ok_k, tot_k = pair_rank(rows, "proxy_Keff", "real_Keff")
    ok_p, tot_p = pair_rank(rows, "proxy_PPF", "real_PPF")

    print("样本 %d 个" % len(rows))
    print("  k_eff  MAE %.2e   相关系数 %.3f   同状态排序正确 %d/%d (%.0f%%)"
          % (mk, ck, ok_k, tot_k, 100.0 * ok_k / tot_k))
    print("  PPF    MAE %.4f   相关系数 %.3f   同状态排序正确 %d/%d (%.0f%%)"
          % (mp, cp, ok_p, tot_p, 100.0 * ok_p / tot_p))

    fig, axs = plt.subplots(1, 2, figsize=(10.5, 4.6))
    for j, (a, b, lbl, fmt, m) in enumerate([
            (rk, pk, "k$_{eff}$", "%.2e", mk),
            (rp, pp, "PPF", "%.4f", mp)]):
        ax = axs[j]
        ax.scatter(b, a, s=24, alpha=.8, edgecolors="none")
        lo = min(min(a), min(b))
        hi = max(max(a), max(b))
        pad = (hi - lo) * .08 or 1e-3
        ax.plot([lo - pad, hi + pad], [lo - pad, hi + pad], "k--", lw=1, label="1:1")
        ax.set_xlabel("proxy %s" % lbl)
        ax.set_ylabel("DONJON %s" % lbl)
        ax.set_title("%s   MAE %s" % (lbl, fmt % m), fontsize=11)
        ax.grid(alpha=.3)
        ax.legend(loc="upper left", fontsize=9)
    fig.suptitle("Proxy vs DONJON (n=%d)" % len(rows), fontsize=12)
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    print("已输出 %s" % out)


if __name__ == "__main__":
    main()
#（注：内容由AI生成）
