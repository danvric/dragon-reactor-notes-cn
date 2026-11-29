#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
parse_dump.py  —— 只读 Linux_x86_64/Candu6.result，不跑 DONJON。
把上次 dump 出来的 4560 个燃耗/功率解析出来，并自检。
"""
import os, re

ROOT = os.getcwd() if os.path.exists(os.path.join(os.getcwd(), "rdonjon")) \
       else "/mnt/e/Programming/Ubuntu22/Version5.0/Donjon"
RES  = os.path.join(ROOT, "Linux_x86_64", "Candu6.result")
NCH, NB, NTOT = 380, 12, 4560

text  = open(RES, errors="ignore").read()
lines = text.splitlines()
print("result 文件 %.1f MB，%d 行" % (len(text) / 1048576.0, len(lines)))

NUM = r"[-+]?[0-9]*\.?[0-9]+(?:[EeDd][-+]?[0-9]+)?"
pat = re.compile(r">\|\s*BV([IBP])\s*(" + NUM + r")")

raw_show = 0
for l in lines:
    if ">|" in l and "BV" in l:
        if raw_show < 4:
            print("原始样本:", repr(l[:140]))
            raw_show += 1

ci = cb = cp = 0
for l in lines:
    m = pat.search(l)
    if m:
        {'I': 0, 'B': 0, 'P': 0}[m.group(1)] += 0
ci = sum(1 for l in lines if re.search(r">\|\s*BVI\s*\d+", l))
cb = sum(1 for l in lines if re.search(r">\|\s*BVB\s*" + NUM, l))
cp = sum(1 for l in lines if re.search(r">\|\s*BVP\s*" + NUM, l))
print("BVI 行=%d   BVB 行=%d   BVP 行=%d   (都应为 %d)" % (ci, cb, cp, NTOT))

bv, bp, cur = {}, {}, None
for l in lines:
    m = pat.search(l)
    if not m:
        continue
    val = m.group(2).replace("D", "E").replace("d", "e")
    if m.group(1) == "I":
        cur = int(float(val))
    elif cur is not None:
        (bv if m.group(1) == "B" else bp)[cur] = float(val)

print("解析得到 燃耗 %d 个，功率 %d 个" % (len(bv), len(bp)))

if len(bv) != NTOT:
    miss = [k for k in range(1, NTOT + 1) if k not in bv]
    print("缺失 %d 个，前 20 个：%s" % (len(miss), miss[:20]))
else:
    avg = sum(bv.values()) / NTOT
    listed = re.findall(r"AVERAGE BURN UP AFTER\s*=\s*([0-9.]+)", text)
    print("4560 燃耗均值 = %.4f   DONJON 报的 AFTER = %s" %
          (avg, " / ".join(listed[-3:]) if listed else "无"))
    print("min=%.1f  max=%.1f" % (min(bv.values()), max(bv.values())))
    for ch, idx in (("Q12", 287), ("O01", 235), ("D15", 44), ("M02", 192)):
        off = (idx - 1) * NB + 1
        print("%s (索引 %d 起): %s" % (ch, off,
              " ".join("%.1f" % bv.get(off + j, -1) for j in range(NB))))

    def w5(d, name):
        ks = sorted(d)
        with open(os.path.join(ROOT, name), "w") as f:
            for s in range(0, len(ks), 5):
                f.write("  " + "  ".join("%11.5f" % d[k] for k in ks[s:s + 5]) + "\n")
    w5(bv, "step1_burnup.txt")
    w5(bp, "step1_bundpw.txt")
    print("已写出 step1_burnup.txt / step1_bundpw.txt（Donjon 根目录）")
