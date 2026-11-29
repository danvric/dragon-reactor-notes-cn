#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""probe_min.py —— v14 的修复版（v14 跑废了，诊断见下）
v14 失败机制（实测 CSV）：
  1) k=0 是陷阱：不换料当步 PPF 最低 → 被反复选中 → 料越烧越深 → 下一步 PPF 更高 → 又选 k=0，
     第 22 步起连续 k=0，125 步里 104 步没换料，Keff 从 1.0015 掉到 0.9186。
  2) 债务补偿没出口：补额条件 prev_ppf<=1.365 永远等不到（PPF 一直在 1.39 以上），debt 滚到 415。
  3) 闭环极敏感：第 9 步选 PPF 1.3435 而非同组 1.3416（差 0.002），第 10 步所有 k=4 候选直接跳到 1.46。
v15 三条硬规则：
  A. 刹车：只有上一步 k=4 才允许扫描降 k → k=0 最多出现一步，下一步强制回到 k=4。
  B. 无债务、无补额、k 上限 4（v14 的 k=6 也可能制造尖峰）。
  C. 选择规则回归 v13：PPF<=ACCEPT 里取 Keff 最高；全超才取 PPF 最低。
依据 probe_zero.py 实测（同一状态）：
  第122步状态 k=0→1.3992 / k=1→1.3853 / k=2→1.4285 / k=3→1.4464 / k=4→1.4349
  第132步状态 k=0→1.3880 / k=1→1.4070 / k=2→1.4187 / k=3→1.4099 / k=4→1.4068
  → PPF 随 k 非单调，且每个状态的最优 k 不同，所以必须“扫”而不是“逐级降”。
  第122步 k=1 同时赢两样（PPF 更低、Keff 更高），因为它排掉了最热通道的旧料又只插 8 个新组件。
阈值：ACCEPT=1.400（硬约束）；TRIG 仅作"合格线"，默认与 ACCEPT 相同（= v13 规则）
逻辑：每步先按 k=4 走（3 个真算候选）；若 3 个候选 PPF 全部 > TRIG 且上一步是 k=4，
      则扫 k=3,2,1,0（各真算 1 个，通道取最热的 k 个、排热端）；PPF<=ACCEPT 里取 Keff 最高。
依据（probe_next.py 实测）：同一状态 k=4→1.4162 / k=3→1.3910 / k=2→1.3730，
      k=3 只付 2.5e-4 的 Keff 就能把 PPF 压回线内。
用法：python3 -u ai_loop15.py [步数] [k=4真算数] [k] [TRIG] [ACCEPT] [起始步]   默认 30 3 4 1.400 1.400
"""
import os, re, sys, time, random, subprocess, shutil, itertools
import numpy as np

ROOT = os.getcwd() if os.path.exists(os.path.join(os.getcwd(), "rdonjon")) \
       else "/mnt/e/Programming/Ubuntu22/Version5.0/Donjon"
DECK    = os.path.join(ROOT, "data", "Candu6.x2m")
RESULT  = os.path.join(ROOT, "Linux_x86_64", "Candu6.result")
SETBURN = os.path.join(ROOT, "data", "Candu6_proc", "SetBurnup.c2m")
BAK     = os.path.join(ROOT, "SetBurnup_orig.c2m")
NAMES   = os.path.join(ROOT, "channels_list.txt")
NTOT, NCH = 4560, 380

MEAN = [4022.96, 10366.6, 5.06829, 2639.11, 5932.4, 8480.44, 1304.82, 2063.65, 5939.49, 8600.51,
        1307.48, 2091.78, 5828.67, 8362.46, 1280.23, 2037.88, 6082.15, 8603.72, 1339.41, 2067.89]
SCALE = [118.044, 366.239, 1.81673, 96.325, 1821.44, 1749.98, 567.979, 396.433, 1752.03, 1570.84,
         550.903, 328.242, 1973.11, 1808.05, 578.022, 354.817, 1581.41, 1393.6, 500.23, 211.261]
COEF_K = [-0.00112291, -0.000418813, 3.50689e-05, -0.000659613, 5.66995e-05, 3.54342e-05, 8.45196e-05,
          -7.67127e-06, -3.63229e-05, 8.26079e-05, 0.000107211, -2.97519e-05, -9.26857e-06, -7.66505e-05,
          8.22141e-05, 4.33331e-05, -3.51274e-05, 3.97244e-06, 8.77803e-05, -1.76072e-05]
COEF_P = [0.00798683, -0.000303867, 0.00745515, 0.0121138, -0.00346296, 0.00365799, 0.00125266,
          -0.00237664, -0.00106501, 0.0115966, 0.00691339, -0.00599781, 0.0051215, -0.00283353,
          0.00212579, 0.000841588, 0.00118701, 0.00161259, -0.00462852, 0.00212511]
B = [0.9922808408737183, 1.3457566499710083]

def predict(v, idx):
    f = [v.mean(), v.max(), v.min(), v.std()]
    for i in idx:
        ax = v[i::380]
        f += [ax.mean(), ax.max(), ax.min(), ax.std()]
    z = (np.array(f) - np.array(MEAN)) / np.array(SCALE)
    return float(z @ np.array(COEF_K) + B[0]), float(z @ np.array(COEF_P) + B[1])

names = [l.strip() for l in open(NAMES) if l.strip()]
if not os.path.exists(BAK):
    shutil.copy(SETBURN, BAK)
orig = open(BAK).read()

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

HEAD = """PROCEDURE assertS SetModel SetReflPro SetDevPro
          SetFuelMap SetBurnup SetDevice SetDetect ;
LINKED_LIST GEOM MATEX TRACK DEVICE MACRO FMAP NEWFLUX
            MACROFUEL MACROFUEL2 MACRO3 SYSTEM FLUX POWER DETECT ;
MODULE DSET: CRE: MACINI: TRIVAT: TRIVAA: NEWMAC: DETECT:
       FLUD: FLPOW: TINST: DELETE: GREP: END:   ;
REAL Keff ;
REAL BV ;
INTEGER MaxR := 30000 ;
GEOM MATEX := SetModel :: <<MaxR>> ;
TRACK := TRIVAT: GEOM :: MAXR <<MaxR>> MCFD 1 ;
DEVICE MATEX := SetDevice MATEX ;
DEVICE := DSET: DEVICE ::
  EDIT 0
  LZC 1 LEVEL .5026 TIME 60. END
  LZC 2 LEVEL .5400 TIME 36. END
  LZC 3 LEVEL .3853 TIME 36. END
  LZC 4 LEVEL .3442 TIME 36. END
  LZC 5 LEVEL .4485 TIME 36. END
  LZC 6 LEVEL .5590 TIME 60. END
  LZC 7 LEVEL .3803 TIME 36. END
  LZC 8 LEVEL .4354 TIME 60. END
  LZC 9 LEVEL .5313 TIME 36. END
  LZC 10 LEVEL .5642 TIME 36. END
  LZC 11 LEVEL .4256 TIME 36. END
  LZC 12 LEVEL .4427 TIME 36. END
  LZC 13 LEVEL .5752 TIME 60. END
  LZC 14 LEVEL .5126 TIME 36. END
 ;
DETECT := SetDetect ;
FMAP MATEX := SetFuelMap MATEX ;
FMAP := SetBurnup FMAP ;
"""

MID = """LINKED_LIST CPOREFL ;
SEQ_ASCII CELNAT REFL ;
CPOREFL := REFL ;
MACRO := SetReflPro CPOREFL ;
LINKED_LIST GT ADJ ZCR STRUC ;
SEQ_ASCII GTUBEB RODB ZCPOB MATSTRB ;
GT := GTUBEB  ;
STRUC := MATSTRB ;
ZCR := ZCPOB   ;
ADJ := RODB   ;
MACRO := SetDevPro MACRO GT ADJ ZCR STRUC ;
LINKED_LIST CPOFUEL ;
SEQ_ASCII CELNAT ;
CPOFUEL := CELNAT ;
MACROFUEL := CRE: CPOFUEL FMAP :: EDIT 0 READ
            TABLE CPOFUEL
            MIX 1 'MIXTRXE    1'
            INST-BURN
            MICRO ALL
            ENDMIX ;
MACROFUEL2 MATEX := MACINI: MATEX MACRO MACROFUEL :: EDIT 0 ;
MACRO3 MATEX := NEWMAC: MATEX MACROFUEL2 DEVICE :: EDIT 0 ;
SYSTEM := TRIVAA: MACRO3 TRACK :: EDIT 0 ;
FLUX := FLUD: SYSTEM TRACK ::  EDIT 0 EXTE 100 1.E-6 ;
POWER NEWFLUX := FLPOW: FMAP FLUX TRACK MATEX :: EDIT 2 PTOT 2061.4 ;
DETECT := DETECT: DETECT NEWFLUX TRACK GEOM :: EDIT 5 REF 0 TIME 0.25 SIMEX ;
"""

DUMP = "".join("GREP: FMAP :: GETVAL 'BURN-INST' %d >>BV<< ;\nECHO \"BVB %d \" BV ;\n"
               % (k, k) for k in range(1, NTOT + 1))

TAIL = """SYSTEM MATEX TRACK MACRO MACROFUEL MACROFUEL2 GEOM DETECT
FMAP := DELETE: SYSTEM MATEX TRACK MACRO MACROFUEL MACROFUEL2 DETECT GEOM FMAP ;
GREP: FLUX :: GETVAL "K-EFFECTIVE" 1 >>Keff<< ;
ECHO "K-EFFECTIVE: " Keff ;
END: ;
QUIT .
"""

def run(chans, nshs, tag, single=False):
    if single:
        s = "FMAP := TINST: FMAP ::\n          EDIT 0\n          TIME 2.0 DAY  ;\n"
        deck0 = True
    else:
        deck0 = False
        s = "FMAP := TINST: FMAP ::\n          EDIT 0\n          TIME 0.8 DAY\n"
    if not deck0:
        for c, sgn in zip(chans, nshs):
            s += "          REFUEL CHAN %s %d\n" % (c, sgn)
        s += "          TIME 1.2 DAY  ;\n"
    deck = HEAD + s + MID + DUMP + TAIL
    for p in (DECK, os.path.join(ROOT, "Candu6.x2m")):
        open(p, "w").write(deck)
    if os.path.exists(RESULT):
        os.remove(RESULT)
    LOG = os.path.join(ROOT, "logs") if os.path.isdir(os.path.join(ROOT, "logs")) else ROOT
    subprocess.run(["./rdonjon", "Candu6.x2m"], cwd=ROOT,
                   stdout=open(os.path.join(LOG, "a15_%s.log" % tag), "w"),
                   stderr=subprocess.STDOUT)
    t = open(RESULT, errors="ignore").read()
    k = pv = None
    for pos in reversed([m.start() for m in re.finditer("K-EFFECTIVE", t)]):
        m = re.search(r"[0-9]*\.[0-9]+(?:[Ee][-+]?\d+)?", t[pos:pos + 140])
        if m:
            k = float(m.group(0)); break
    for m in re.finditer(r"MAX/AVG\s*=\s*([0-9.]+)", t):
        pv = float(m.group(1))
    d = {}
    for l in t.splitlines():
        m = re.search(r">\|\s*BVB\s+(\d+)\s+([-+]?[0-9.]+(?:[eE][-+]?\d+)?)", l)
        if m:
            d[int(m.group(1))] = float(m.group(2))
    b = np.array([d[j] for j in range(1, NTOT + 1)]) if len(d) == NTOT else None
    return k, pv, b


# ============ probe_min.py 主体 ============
START = int(sys.argv[1]) if len(sys.argv) > 1 else 122
NPROBE = int(sys.argv[2]) if len(sys.argv) > 2 else 10
Z = os.path.join(ROOT, "states_v13.npz")
z = np.load(Z)
key = "s%d" % (START - 1)
if key not in z:
    key = "s%03d" % (START - 1)
b0 = z[key]
state = rebuild(orig, b0.astype(float))
v = parse_vals(state)
A  = np.array([v[(c - 1)::380][4:12].mean() for c in range(1, NCH + 1)])
Bv = np.array([v[(c - 1)::380][:8].mean()  for c in range(1, NCH + 1)])
dis = np.maximum(A, Bv)
sgn = np.where(A >= Bv, 8, -8)
order = [int(c) for c in np.argsort(-dis)]
print("=" * 78)
print("状态 %s（第 %d 步之前）最热 4 个：%s" % (key, START, " ".join(names[i] for i in order[:4])))

cands = []
def add(tag, idxs, flip=()):
    cands.append((tag, tuple(idxs), tuple((-int(sgn[i]) if i in flip else int(sgn[i])) for i in idxs)))

add("最热4",   order[0:4])
add("热5-8",   order[4:8])
add("热9-12",  order[8:12])
add("热13-16", order[12:16])
add("0-1+4-5", order[0:2] + order[4:6])
add("0-1+8-9", order[0:2] + order[8:10])
add("0-3翻开一端", order[0:4], flip=(order[3],))
add("0-1+4-5翻一个", order[0:2] + order[4:6], flip=(order[5],))
add("最热4全反", order[0:4], flip=tuple(order[0:4]))
add("0-1+12-13", order[0:2] + order[12:14])
cands = cands[:NPROBE]

t0 = time.time()
best = None
for tag, c, sg in cands:
    open(SETBURN, "w").write(state)
    kk, pp, bb = run([names[i] for i in c], [int(x) for x in sg], "pm_%s" % tag)
    ok = (pp or 9) <= 1.400
    print("  %-14s %-26s 方向 %-14s Keff=%.7f  PPF=%.4f  %s  %.0fs"
          % (tag, " ".join(names[i] for i in c), " ".join("%+d" % x for x in sg),
             kk or 0, pp or 0, "OK" if ok else "超", time.time() - t0))
    if pp is not None and (best is None or pp < best[1]):
        best = (tag, pp, kk)
open(SETBURN, "w").write(orig)
print("-" * 78)
if best:
    print("最好：%s  PPF=%.4f  Keff=%.7f  → %s" % (best[0], best[1], best[2],
          "可行（固定换料率就能压住这一状态）" if best[1] <= 1.400 else "仍超线"))
print("参考：v13 该步 k=1 得 1.3853 / k=4（代理前三）得 1.4188,1.4388,1.4249")
#（注：内容由AI生成）
