#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""probe_state.py —— 15 秒单步自检：查清 4560 个燃耗值在「读文件 → 真算 → 导出 → 写回」这条链上哪里走样。
直接复用 ai_loop4.py 里的同一套函数（不重复实现，避免两份代码不一致），只跑一步。
用法：把本文件和 ai_loop4.py 放在 Donjon 根目录，python3 probe_state.py"""
import os, re, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
src = open(os.path.join(HERE, "ai_loop4.py")).read().split("out = open(")[0]
ns = {"__name__": "probe"}
exec(compile(src, "ai_loop4_head", "exec"), ns)

parse_vals, rebuild, run, names = ns["parse_vals"], ns["rebuild"], ns["run"], ns["names"]
orig, SETBURN = ns["orig"], ns["SETBURN"]

def stats(tag, v):
    cm1 = np.array([v[i::380].mean() for i in range(380)])         # 层优先：index=(c-1)+380*(j-1)
    cm2 = np.array([v[i * 12:(i + 1) * 12].mean() for i in range(380)])  # 通道优先
    top1 = float(np.sort(cm1)[-4:].sum()); top2 = float(np.sort(cm2)[-4:].sum())
    print("%-14s n=%d mean=%.1f median=%.1f max=%.1f 零值(<10)=%d" % (tag, len(v), v.mean(), np.median(v), v.max(), (v < 10).sum()))
    print("%-14s 层优先 top4=%.0f (max%.0f min%.0f) | 通道优先 top4=%.0f | 两约定一致? %s"
          % ("", top1, cm1.max(), cm1.min(), top2, "是" if abs(top1 - top2) < 1e-6 else "否"))
    return cm1, cm2

print("ROOT =", ns["ROOT"])
print("BAK  =", ns["BAK"])
print("SETBURN =", ns["SETBURN"], "| 存在:", os.path.exists(ns["SETBURN"]))
print("=" * 78)
print("【1】起始状态（SetBurnup_orig 文本解析）")
cm, _ = stats("orig", parse_vals(orig))

print("\n【2】用燃耗最高的 4 个通道真算一步")
top4 = [int(c) for c in np.argsort(-cm)[-4:][::-1]]
print("    通道:", " ".join(names[i] for i in top4))
print("    这 4 个通道的 12 层燃耗:", [round(float(x), 1) for x in parse_vals(orig)[top4[0]::380]])
k, p, b = run([names[i] for i in top4], "probe")
print("    Keff=%.7f  PPF=%.4f  导出燃耗数组: %s" % (k, p, "OK" if b is not None else "失败"))

print("\n【3】真算导出后（DONJON 返回的 4560 个值）")
if b is not None:
    cmb, _ = stats("dump", b)
    print("    换料通道在导出值里的 12 层燃耗:", [round(float(x), 1) for x in b[top4[0]::380]])

print("\n【4】写回文本后再解析一次（模拟下一步开头）")
if b is not None:
    txt = rebuild(orig, b)
    v2 = parse_vals(txt)
    stats("rebuild", v2)
    open("probe_state_dump.txt", "w").write(txt)
    np.save("probe_burnup.npy", b)
    print("    已存 probe_burnup.npy / probe_state_dump.txt，可回传")
print("=" * 78)
