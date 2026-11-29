#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""probe_next.py —— 40 秒内回答四个问题（不写回任何状态文件，跑完自动还原）：
 A. 官方算例能不能复现？官方那次 PPF 是多少？（官方写死 Keff=0.9962499，3.1 天烧深）
 B. 同样 3.1 天、同样 4 个通道，用我们的选道+排热端，Keff/PPF 是多少？（公平对比）
 C. 在第 29 步之前那个状态（超线 1.4289 那步），换 k=4/3/2 分别是什么 PPF？（k 是不是有效旋钮）
 D. 复现第 29 步的原动作，验证状态续算等价
用法：python3 -u probe_next.py        （需 states_m0.npz 在 Donjon 根目录）
"""
import os, re, sys, time, numpy as np

ROOT = os.getcwd() if os.path.exists(os.path.join(os.getcwd(), "rdonjon")) \
       else "/mnt/e/Programming/Ubuntu22/Version5.0/Donjon"
DECK    = os.path.join(ROOT, "data", "Candu6.x2m")
RESULT  = os.path.join(ROOT, "Linux_x86_64", "Candu6.result")
SETBURN = os.path.join(ROOT, "data", "Candu6_proc", "SetBurnup.c2m")
BAK     = os.path.join(ROOT, "SetBurnup_orig.c2m")
NAMES   = os.path.join(ROOT, "channels_list.txt")
NTOT = 4560

names = [l.strip() for l in open(NAMES) if l.strip()]

HEAD = open(os.path.join(ROOT, "ai_loop12.py"), errors="ignore").read()
HEAD = HEAD.split('HEAD = """')[1].split('"""')[0]
MID  = open(os.path.join(ROOT, "ai_loop12.py"), errors="ignore").read()
MID  = MID.split('MID = """')[1].split('"""')[0]
TAIL = """SYSTEM MATEX TRACK MACRO MACROFUEL MACROFUEL2 GEOM DETECT
FMAP := DELETE: SYSTEM MATEX TRACK MACRO MACROFUEL MACROFUEL2 DETECT GEOM FMAP ;
GREP: FLUX :: GETVAL "K-EFFECTIVE" 1 >>Keff<< ;
ECHO "K-EFFECTIVE: " Keff ;
END: ;
QUIT .
"""

orig = open(BAK).read() if os.path.exists(BAK) else open(SETBURN).read()

def parse_vals(text):
    L = text.split("\n")
    ib = next(i for i, l in enumerate(L) if l.strip().startswith("INST-BVAL"))
    ip = next(i for i, l in enumerate(L) if l.strip().startswith("BUNDLE-POW"))
    return np.array([float(x) for x in " ".join(L[ib + 1:ip]).replace(";", " ").split()[:NTOT]])

def rebuild(text, vals):
    L = text.split("\n")
    ib = next(i for i, l in enumerate(L) if l.strip().startswith("INST-BVAL"))
    ip = next(i for i, l in enumerate(L) if l.strip().startswith("BUNDLE-POW"))
    rows = ["  " + "".join("%12.5f" % x for x in vals[s:s + 5]) for s in range(0, len(vals), 5)]
    return "\n".join(L[:ib + 1] + rows + L[ip:])

def run(body, tag):
    deck = HEAD + body + MID + TAIL
    for p in (DECK, os.path.join(ROOT, "Candu6.x2m")):
        open(p, "w").write(deck)
    if os.path.exists(RESULT):
        os.remove(RESULT)
    LOG = os.path.join(ROOT, "logs") if os.path.isdir(os.path.join(ROOT, "logs")) else ROOT
    t0 = time.time()
    os.system("./rdonjon Candu6.x2m > %s 2>&1" % os.path.join(LOG, "pn_%s.log" % tag))
    dt = time.time() - t0
    t = open(RESULT, errors="ignore").read()
    k = pv = None
    for pos in reversed([m.start() for m in re.finditer("K-EFFECTIVE", t)]):
        m = re.search(r"[0-9]*\.[0-9]+(?:[Ee][-+]?\d+)?", t[pos:pos + 140])
        if m:
            k = float(m.group(0)); break
    for m in re.finditer(r"MAX/AVG\s*=\s*([0-9.]+)", t):
        pv = float(m.group(1))
    return k, pv, dt

def tinst_official(c4, d4):
    return ("""FMAP := TINST: FMAP  ::
          EDIT 0
          TIME  .2  DAY REFUEL CHAN %s  %+d
          TIME  .2  DAY REFUEL CHAN %s  %+d
                        REFUEL CHAN %s  %+d
          TIME  .1  DAY REFUEL CHAN %s  %+d
          TIME 2.4  DAY  ;
""" % (c4[0], d4[0], c4[1], d4[1], c4[2], d4[2], c4[3], d4[3]))

def tinst_loop(cs, ds, t1="0.8", t2="1.2"):
    s = "FMAP := TINST: FMAP ::\n          EDIT 0\n          TIME %s DAY\n" % t1
    for c, d in zip(cs, ds):
        s += "          REFUEL CHAN %s %+d\n" % (c, d)
    return s + "          TIME %s DAY  ;\n" % t2

def hot_dirs(v):
    A  = np.array([v[(c - 1)::380][4:12].mean() for c in range(1, 381)])
    Bv = np.array([v[(c - 1)::380][:8].mean()  for c in range(1, 381)])
    dis = np.maximum(A, Bv)
    sgn = np.where(A >= Bv, 8, -8)
    return A, Bv, dis, sgn

print("=" * 78)
v0 = parse_vals(orig)
A0, B0, dis0, sgn0 = hot_dirs(v0)
o = np.argsort(-dis0)
print("初始态：top4 燃耗 %s  值 %.0f/%.0f/%.0f/%.0f"
      % (" ".join(names[i] for i in o[:4]), dis0[o[0]], dis0[o[1]], dis0[o[2]], dis0[o[3]]))

print("\n[A] 官方算例复现（Q12 O01 D15 M02 全 +8，3.1 天；官方写死 Keff=0.9962499）")
open(SETBURN, "w").write(orig)
k, p, dt = run(tinst_official(["Q12", "O01", "D15", "M02"], [8, 8, 8, 8]), "official")
print("    Keff=%.7f  (官方 0.9962499，差 %+.1e)   PPF=%.4f   %.0fs"
      % (k, (k or 0) - 0.9962499, p or 0, dt))

print("\n[B] 同样 3.1 天、同样 4 通道，用我们的选道 + 排热端")
c4 = [names[i] for i in o[:4]]; d4 = [int(sgn0[i]) for i in o[:4]]
open(SETBURN, "w").write(orig)
k, p, dt = run(tinst_official(c4, d4), "ours31")
print("    %s 方向 %s" % (" ".join(c4), " ".join("%+d" % x for x in d4)))
print("    Keff=%.7f  (相对官方 %+.1e)   PPF=%.4f   %.0fs" % (k, (k or 0) - 0.9962499, p or 0, dt))

# ---- 第 29 步之前的状态
z = np.load(os.path.join(ROOT, "states_m0.npz"))
v28 = z["s28"].astype(float)
A, Bv, dis, sgn = hot_dirs(v28)
o2 = np.argsort(-dis)
st28 = rebuild(orig, v28)

print("\n[D] 复现第 29 步原动作（D12 -8, V06 +8, E09 -8, R14 +8），预期 PPF=1.4289 Keff=1.0009260")
open(SETBURN, "w").write(st28)
k, p, dt = run(tinst_loop(["D12", "V06", "E09", "R14"], [-8, 8, -8, 8]), "s29ref")
print("    Keff=%.7f  PPF=%.4f   %.0fs" % (k, p or 0, dt))

print("\n[C] 同一状态，改 k（都是排热端、都取最热的 k 个）")
for kk in (4, 3, 2):
    cs = [names[i] for i in o2[:kk]]; ds = [int(sgn[i]) for i in o2[:kk]]
    open(SETBURN, "w").write(st28)
    k, p, dt = run(tinst_loop(cs, ds), "s29k%d" % kk)
    print("    k=%d  %-22s 方向 %s  Keff=%.7f  PPF=%.4f  %.0fs"
          % (kk, " ".join(cs), " ".join("%+d" % x for x in ds), k, p or 0, dt))

open(SETBURN, "w").write(orig)
print("\nSetBurnup.c2m 已还原")
#（注：内容由AI生成）
