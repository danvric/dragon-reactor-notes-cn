#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""probe_zero.py —— 在超线状态的原地，测“少换/不换”能不能把 PPF 压回 1.40 以下。
用 states_v13.npz 直接跳状态，每次真算约 5 秒。
用法：python3 -u probe_zero.py [步号]     默认测第 122 步之前和第 132 步之前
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

src = open(os.path.join(ROOT, "ai_loop13.py"), errors="ignore").read()
HEAD = src.split('HEAD = """')[1].split('"""')[0]
MID  = src.split('MID = """')[1].split('"""')[0]
TAIL = """SYSTEM MATEX TRACK MACRO MACROFUEL MACROFUEL2 GEOM DETECT
FMAP := DELETE: SYSTEM MATEX TRACK MACRO MACROFUEL MACROFUEL2 DETECT GEOM FMAP ;
GREP: FLUX :: GETVAL "K-EFFECTIVE" 1 >>Keff<< ;
ECHO "K-EFFECTIVE: " Keff ;
END: ;
QUIT .
"""
orig = open(BAK).read()

def rebuild(text, vals):
    L = text.split("\n")
    ib = next(i for i, l in enumerate(L) if l.strip().startswith("INST-BVAL"))
    ip = next(i for i, l in enumerate(L) if l.strip().startswith("BUNDLE-POW"))
    rows = ["  " + "".join("%12.5f" % x for x in vals[s:s + 5]) for s in range(0, len(vals), 5)]
    return "\n".join(L[:ib + 1] + rows + L[ip:])

def run(chans, nshs, tag, single=False):
    if single:                                   # 无换料时的写法：一段 TIME 2.0 DAY
        s = "FMAP := TINST: FMAP ::\n          EDIT 0\n          TIME 2.0 DAY  ;\n"
    else:
        s = "FMAP := TINST: FMAP ::\n          EDIT 0\n          TIME 0.8 DAY\n"
        for c, sg in zip(chans, nshs):
            s += "          REFUEL CHAN %s %d\n" % (c, sg)
        s += "          TIME 1.2 DAY  ;\n"
    deck = HEAD + s + MID + TAIL
    for p in (DECK, os.path.join(ROOT, "Candu6.x2m")):
        open(p, "w").write(deck)
    if os.path.exists(RESULT):
        os.remove(RESULT)
    LOG = os.path.join(ROOT, "logs") if os.path.isdir(os.path.join(ROOT, "logs")) else ROOT
    t0 = time.time()
    os.system("./rdonjon Candu6.x2m > %s 2>&1" % os.path.join(LOG, "pz_%s.log" % tag))
    t = open(RESULT, errors="ignore").read()
    k = pv = None
    for pos in reversed([m.start() for m in re.finditer("K-EFFECTIVE", t)]):
        m = re.search(r"[0-9]*\.[0-9]+(?:[Ee][-+]?\d+)?", t[pos:pos + 140])
        if m:
            k = float(m.group(0)); break
    for m in re.finditer(r"MAX/AVG\s*=\s*([0-9.]+)", t):
        pv = float(m.group(1))
    if k is None:
        print("    [!] 解析不到 Keff，%s 尾部：" % os.path.basename(RESULT))
        print("    " + "\n    ".join(open(RESULT, errors="ignore").read().strip().splitlines()[-6:]))
    return k, pv, time.time() - t0

z = np.load(os.path.join(ROOT, "states_v13.npz"))
STEPS = [int(x) for x in sys.argv[1:]] or [122, 132]
for S in STEPS:
    v = z["s%02d" % (S - 1)].astype(float)
    A  = np.array([v[(c - 1)::380][4:12].mean() for c in range(1, 381)])
    Bv = np.array([v[(c - 1)::380][:8].mean()  for c in range(1, 381)])
    dis = np.maximum(A, Bv); sgn = np.where(A >= Bv, 8, -8)
    o = np.argsort(-dis)
    st = rebuild(orig, v)
    print("=" * 76)
    print("第 %d 步之前的状态（s%02d）：最热 4 个 %s" % (S, S - 1, " ".join(names[i] for i in o[:4])))
    open(SETBURN, "w").write(st)
    k0, p0, dt = run([], [], "s%03d_k0a" % S)
    if k0 is None:                              # 两段 TIME 不通就换成一段
        open(SETBURN, "w").write(st)
        k0, p0, dt = run([], [], "s%03d_k0b" % S, single=True)
    print("  k=0（本步不换料）      Keff=%s PPF=%s  %.0fs"
          % ("%.7f" % k0 if k0 else "None", "%.4f" % p0 if p0 else "None", dt))
    for kk in (1, 2, 3, 4):
        cs = [names[i] for i in o[:kk]]; ds = [int(sgn[i]) for i in o[:kk]]
        open(SETBURN, "w").write(st)
        k1, p1, dt = run(cs, ds, "s%03d_k%d" % (S, kk))
        print("  k=%d %-14s 方向 %-12s Keff=%.7f  PPF=%.4f  %.0fs"
              % (kk, " ".join(cs), " ".join("%+d" % x for x in ds), k1, p1 or 0, dt))
open(SETBURN, "w").write(orig)
print("\nSetBurnup.c2m 已还原")
#（注：内容由AI生成）
