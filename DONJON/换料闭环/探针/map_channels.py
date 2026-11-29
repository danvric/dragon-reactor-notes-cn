#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""map_channels.py —— 3 秒：从 channels_list.txt 重建 380 通道的栅格布局与邻接表。
不跑 DONJON，只读一个文本文件。输出：
  1) 22x22 的 ASCII 栅格（# 有通道，. 空位）
  2) 邻接统计（每通道有几个邻居、全场一共多少对相邻）
  3) 存 channel_geom.json（每通道的邻居名），供换料策略用
"""
import json, os, sys

ROOT = "/mnt/e/Programming/Ubuntu22/Version5.0/Donjon"
P = os.path.join(ROOT, "channels_list.txt")
names = [l.strip() for l in open(P) if l.strip()]
print("通道总数 = %d" % len(names))

LET = sorted({n[0] for n in names})
NUM = sorted({n[1:] for n in names})
print("字母 %d 个: %s" % (len(LET), "".join(LET)))
print("数字 %d 个: %s" % (len(NUM), " ".join(NUM)))

S = set(names)
print("\n栅格（行=字母，列=数字）:")
hdr = "     " + "".join(("%3s" % d) for d in NUM)
print(hdr)
ncell = 0
for a in LET:
    line = "  %s  " % a
    for d in NUM:
        if a + d in S:
            line += "  #"; ncell += 1
        else:
            line += "  ."
    print(line)
print("栅格占用 %d / %d 个位置，空 %d" % (ncell, len(LET) * len(NUM), len(LET) * len(NUM) - ncell))

def neighbors(n, diag=False):
    a, d = n[0], n[1:]
    ai = LET.index(a); dj = NUM.index(d)
    out = []
    steps = [(1, 0), (-1, 0), (0, 1), (0, -1)]
    if diag:
        steps += [(1, 1), (1, -1), (-1, 1), (-1, -1)]
    for da, dd in steps:
        ia, jd = ai + da, dj + dd
        if 0 <= ia < len(LET) and 0 <= jd < len(NUM):
            c = LET[ia] + NUM[jd]
            if c in S:
                out.append(c)
    return out

adj4 = {n: neighbors(n) for n in names}
cnt = [len(v) for v in adj4.values()]
pairs = sum(cnt) // 2
print("\n4 邻域: 每通道平均 %.2f 个邻居；孤立格 %d 个；总相邻对数 %d"
      % (sum(cnt) / len(cnt), sum(1 for c in cnt if c == 0), pairs))
adj8 = {n: neighbors(n, True) for n in names}
print("8 邻域: 每通道平均 %.2f 个邻居" % (sum(len(v) for v in adj8.values()) / len(adj8)))
print("样例: %s 的 4 邻居 = %s" % (names[0], adj4[names[0]]))

json.dump({"names": names, "adj4": adj4, "adj8": adj8},
          open(os.path.join(ROOT, "channel_geom.json"), "w"), ensure_ascii=False)
print("\n已写 channel_geom.json")
#（注：内容由AI生成）
