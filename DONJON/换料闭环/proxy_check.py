#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""proxy_check.py —— 代理精度对账：代理怎么说，DONJON 真算怎么算。

背景：闭环里每步先用 20 维 Ridge 代理给候选排序，再真算 3~7 个做判定。
      文档里只写了 "Keff MAE 2.4e-4、PPF MAE 0.021" 这一句话，没有原始对账数据。
      这个脚本补上：抽若干步，每步拿两个动作，代理预测 + DONJON 真算，画散点、出表。

用法（在 Donjon 根目录，需 states_v16.npz 与 ai_loop16.py 在同目录）：
    python3 -u proxy_check.py            # 默认 20 步 × 2 动作 ≈ 5 分钟
    python3 -u proxy_check.py 10         # 10 步，约 2.5 分钟

产出：proxy_check.csv、fig_proxy.png，屏幕上打印 MAE / 最大偏差。
不改任何状态文件，跑完把 SetBurnup.c2m 还原。

原理：直接从 ai_loop16.py 里"抠"出 predict / parse_vals / rebuild / run 和它的常数，
      不在本脚本里复制一份，避免两边公式走样。抠的方式是读源码 AST，只要函数定义和
      纯常量赋值，跳过一切有副作用的语句。
"""
import ast
import csv
import os
import sys

import numpy as np

ROOT = os.getcwd() if os.path.exists(os.path.join(os.getcwd(), "rdonjon")) \
       else "/mnt/e/Programming/Ubuntu22/Version5.0/Donjon"
SRC = os.path.join(ROOT, "ai_loop16.py")
NPZ = os.path.join(ROOT, "states_v16.npz")
NSNAP = int(sys.argv[1]) if len(sys.argv) > 1 else 20

KEEP_FUNC = {"predict", "parse_vals", "rebuild", "run"}
KEEP_NAME = {"NTOT", "NCH", "MEAN", "SCALE", "COEF_K", "COEF_P", "B",
             "HEAD", "MID", "TAIL", "DUMP"}


def load_core():
    """从 ai_loop16.py 里取出纯定义，跳过会执行动作的语句"""
    src = open(SRC, encoding="utf-8").read()
    tree = ast.parse(src)
    ns = {"np": np, "os": os, "re": __import__("re"),
          "subprocess": __import__("subprocess"), "shutil": __import__("shutil"),
          "random": __import__("random"), "time": __import__("time")}
    picked = 0
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in KEEP_FUNC:
            exec(compile(ast.Module(body=[node], type_ignores=[]), SRC, "exec"), ns)
            picked += 1
        elif isinstance(node, ast.Assign):
            ids = set()
            for t in node.targets:
                if isinstance(t, ast.Name):
                    ids.add(t.id)
                elif isinstance(t, ast.Tuple):
                    ids.update(e.id for e in t.elts if isinstance(e, ast.Name))
            if ids and ids <= KEEP_NAME:          # 纯常量、不引用别的变量
                exec(compile(ast.Module(body=[node], type_ignores=[]), SRC, "exec"), ns)
                picked += 1
    missing = (KEEP_FUNC | KEEP_NAME) - set(ns)
    if missing:
        print("[!] ai_loop16.py 里没找到：%s" % ", ".join(sorted(missing)))
        sys.exit(1)
    # 注入路径变量（run() 需要）
    ns["ROOT"] = ROOT
    ns["DECK"] = os.path.join(ROOT, "data", "Candu6.x2m")
    ns["RESULT"] = os.path.join(ROOT, "Linux_x86_64", "Candu6.result")
    ns["SETBURN"] = os.path.join(ROOT, "data", "Candu6_proc", "SetBurnup.c2m")
    ns["BAK"] = os.path.join(ROOT, "SetBurnup_orig.c2m")
    ns["NAMES"] = os.path.join(ROOT, "channels_list.txt")
    return ns, picked


def main():
    if not os.path.exists(SRC):
        print("找不到 ai_loop16.py，请在 Donjon 根目录运行"); sys.exit(1)
    if not os.path.exists(NPZ):
        print("找不到 states_v16.npz（每步燃耗场快照），先跑 ai_loop16.py 才有"); sys.exit(1)

    ns, picked = load_core()
    print("从 ai_loop16.py 取到 %d 个定义（函数 %d + 常量）" % (picked, len(KEEP_FUNC)))
    names = [l.strip() for l in open(ns["NAMES"]) if l.strip()]
    assert len(names) == ns["NCH"], "channels_list.txt 不是 380 行"

    orig = open(ns["BAK"]).read() if os.path.exists(ns["BAK"]) else open(ns["SETBURN"]).read()
    z = np.load(NPZ)
    # 键名是 s%02d，混合宽度（s05 / s100 / s180），必须按数字排序
    keys = [k for k in z.files if z[k] is not None]
    try:
        keys.sort(key=lambda k: int(k.lstrip("s")))
    except ValueError:
        keys.sort()
    if len(keys) < 3:
        print("states_v16.npz 里只有 %d 个快照，不够" % len(keys)); sys.exit(1)

    # 均匀抽步，去掉首尾各一个
    pos = np.linspace(1, len(keys) - 2, min(NSNAP, len(keys) - 2)).round().astype(int)
    sub = sorted({keys[i] for i in pos}, key=lambda k: int(k.lstrip("s")) if k[1:].isdigit() else 0)

    rows = []
    t_total = __import__("time").time()
    try:
        for n, key in enumerate(sub, 1):
            v = ns["parse_vals"](ns["rebuild"](orig, z[key].astype(float)))
            A = np.array([v[(c - 1)::380][4:12].mean() for c in range(1, ns["NCH"] + 1)])
            Bv = np.array([v[(c - 1)::380][:8].mean() for c in range(1, ns["NCH"] + 1)])
            dis = np.maximum(A, Bv)
            sgn = np.where(A >= Bv, 8, -8)
            order = [int(c) for c in np.argsort(-dis)]

            hot4 = tuple(order[:4])
            cool = tuple(order[8:12])          # 冷窗口里的头 4 个（v16 找的就是这一带）
            actions = [("hot4", hot4), ("cool4", cool)]

            for tag, c in actions:
                pk, pp = ns["predict"](v, list(c))
                open(ns["SETBURN"], "w").write(
                    ns["rebuild"](orig, z[key].astype(float)))
                kk, pp_real, _ = ns["run"]([names[i] for i in c],
                                           [int(sgn[i]) for i in c],
                                           "pc_%s_%s" % (key, tag))
                rows.append((key, tag, " ".join(names[i] for i in c),
                             round(pk, 7), kk and round(kk, 7),
                             round(pp, 4), pp_real and round(pp_real, 4)))
                dk = (kk - pk) if kk else float("nan")
                dp = (pp_real - pp) if pp_real else float("nan")
                print("[%2d/%2d] %s %-6s %-22s  Keff %.6f→%.6f (%+.1e)   PPF %.4f→%.4f (%+.4f)  %.0fs"
                      % (n, len(sub), key, tag, " ".join(names[i] for i in c),
                         pk, kk or 0, dk, pp, pp_real or 0, dp,
                         __import__("time").time() - t_total))
    finally:
        open(ns["SETBURN"], "w").write(orig)
        print("\nSetBurnup.c2m 已还原")

    with open("proxy_check.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["step", "action", "channels", "proxy_Keff", "real_Keff",
                    "proxy_PPF", "real_PPF"])
        w.writerows(rows)

    rk = np.array([r[4] for r in rows], float)
    pk = np.array([r[3] for r in rows], float)
    rp = np.array([r[6] for r in rows], float)
    pp = np.array([r[5] for r in rows], float)
    mae_k = np.nanmean(np.abs(rk - pk))
    mae_p = np.nanmean(np.abs(rp - pp))
    mx_k = np.nanmax(np.abs(rk - pk))
    mx_p = np.nanmax(np.abs(rp - pp))
    print("\n样本 %d 个     Keff MAE %.2e  最大偏差 %.2e" % (len(rows), mae_k, mx_k))
    print("              PPF  MAE %.4f   最大偏差 %.4f" % (mae_p, mx_p))
    print("PPF 偏差超过 0.02 的比例：%.1f%%"
          % (100 * np.nanmean(np.abs(rp - pp) > 0.02)))

    # ---- 散点图
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axs = plt.subplots(1, 2, figsize=(10.5, 4.6))
    for j, (a, b, lbl, unit, lim) in enumerate([
            (rk, pk, "k_eff", "", None), (rp, pp, "PPF", "", None)]):
        ax = axs[j]
        ax.scatter(b, a, s=22, alpha=.75)
        lo = min(np.nanmin(a), np.nanmin(b)); hi = max(np.nanmax(a), np.nanmax(b))
        pad = (hi - lo) * .08 or 1e-3
        ax.plot([lo - pad, hi + pad], [lo - pad, hi + pad], "k--", lw=1)
        ax.set_xlabel("proxy %s" % lbl); ax.set_ylabel("DONJON %s" % lbl)
        mae = mae_k if j == 0 else mae_p
        ax.set_title("%s : MAE %.2e" % (lbl, mae) if j == 0
                     else "%s : MAE %.4f" % (lbl, mae))
        ax.grid(alpha=.3)
    fig.suptitle("proxy vs DONJON (n=%d)" % len(rows))
    fig.tight_layout(); fig.savefig("fig_proxy.png", dpi=150)
    print("已输出 proxy_check.csv / fig_proxy.png")


if __name__ == "__main__":
    main()
#（注：内容由AI生成）
