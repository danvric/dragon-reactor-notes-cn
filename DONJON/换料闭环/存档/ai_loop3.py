#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ai_loop3.py —— 30 步「反应性中性」闭环。
上一版暴露的物理事实：换料对 Keff 的调节余量只有 ~1e-4/步，而烧 2 天要 -3~4e-4，
所以 Keff 一旦被牺牲就救不回来。因此本版不再把 Keff 当软目标，改为硬约束：
  先算出「贪心 top4」的反应性基准，只允许在 基准-1e-4 以内的候选里挑 PPF 最小的
  （真算后再用三个结果的最高 Keff 做一次实测包络过滤），做到「反应性不减、PPF 尽量低」。
"""
import os, re, time, random, subprocess, shutil
import numpy as np

ROOT = os.getcwd() if os.path.exists(os.path.join(os.getcwd(), "rdonjon")) \
       else "/mnt/e/Programming/Ubuntu22/Version5.0/Donjon"
DECK    = os.path.join(ROOT, "data", "Candu6.x2m")
RESULT  = os.path.join(ROOT, "Linux_x86_64", "Candu6.result")
SETBURN = os.path.join(ROOT, "data", "Candu6_proc", "SetBurnup.c2m")
BAK     = os.path.join(ROOT, "SetBurnup_orig.c2m")
NAMES   = os.path.join(ROOT, "channels_list.txt")
NTOT, NCH = 4560, 380

NSTEP, M_CAND, M_REAL, POOL = 30, 300, 3, 20
BAND = 1.0e-4          # 反应性中性带（预测） / 实测带 1.2e-4
random.seed(20261129)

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

def run(chans, tag):
    s = "FMAP := TINST: FMAP ::\n          EDIT 0\n          TIME 0.8 DAY\n"
    for c in chans:
        s += "          REFUEL CHAN %s  8\n" % c
    s += "          TIME 1.2 DAY  ;\n"
    deck = HEAD + s + MID + DUMP + TAIL
    for p in (DECK, os.path.join(ROOT, "Candu6.x2m")):
        open(p, "w").write(deck)
    if os.path.exists(RESULT):
        os.remove(RESULT)
    LOG = os.path.join(ROOT, "logs") if os.path.isdir(os.path.join(ROOT, "logs")) else ROOT
    subprocess.run(["./rdonjon", "Candu6.x2m"], cwd=ROOT,
                   stdout=open(os.path.join(LOG, "ai3_%s.log" % tag), "w"),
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

out = open(os.path.join(ROOT, "ai_loop30_v3.csv"), "w")
out.write("Step,Day,Real_Keff,Real_PPF,Pred_Keff,Pred_PPF,Channels,PoolReal,PoolKeff,AnchorPredK\n")
state = orig
off_k = off_p = 0.0
errs_k, errs_p = [], []
t0 = time.time()
try:
    for step in range(1, NSTEP + 1):
        v = parse_vals(state)
        cm = np.array([v[(c - 1)::380].mean() for c in range(1, NCH + 1)])
        pool = [int(c) - 1 for c in np.argsort(-cm)[:POOL]]
        anchor = tuple(sorted(pool[:4]))
        pk0, pp0 = predict(v, list(anchor))
        anchor_k = pk0 + off_k
        cands, seen = [anchor], {anchor}
        while len(cands) < M_CAND:
            s = tuple(sorted(random.sample(pool, 4)))
            if s not in seen:
                seen.add(s); cands.append(s)
        scored = []
        for c in cands:
            pk, pp = predict(v, list(c))
            pk += off_k; pp += off_p
            if pk < anchor_k - BAND:      # 反应性中性带：比基准低超过 1e-4 的直接出局
                continue
            scored.append((pp, pk, c))
        if len(scored) < M_REAL:
            scored = []
            for c in cands:
                pk, pp = predict(v, list(c)); pk += off_k; pp += off_p
                scored.append((pp, pk, c))
        scored.sort(key=lambda x: x[0])
        trials = scored[:M_REAL]
        real = []
        for j, (pp, pk, c) in enumerate(trials):
            open(SETBURN, "w").write(state)
            k, p, b = run([names[i] for i in c], "s%02d_%d" % (step, j))
            real.append((k, p, b, c, pk, pp))
        kmax = max(r[0] for r in real if r[0] is not None)
        band = [r for r in real if r[0] is not None and r[0] >= kmax - 1.2e-4 and (r[1] or 9) <= 1.40]
        if band:
            best = min(band, key=lambda r: r[1])
        else:
            cand2 = [r for r in real if r[0] is not None]
            best = max(cand2, key=lambda r: r[0])
        k, p, b, c, pk, pp = best
        if k is not None and p is not None:
            errs_k.append(k - predict(v, list(c))[0]); errs_p.append(p - predict(v, list(c))[1])
            off_k = float(np.mean(errs_k[-5:])); off_p = float(np.mean(errs_p[-5:]))
        print("step%02d K=%.7f PPF=%.4f | 实测包络 K:%s PPF:%s | 选中 %s | 基准预测K=%.6f | %.0fs"
              % (step, k, p, "/".join("%.6f" % (r[0] or 0) for r in real),
                 "/".join("%.4f" % (r[1] or 0) for r in real), " ".join(names[i] for i in c),
                 anchor_k, time.time() - t0))
        out.write("%d,%d,%.7f,%.4f,%.5f,%.4f,\"['%s']\",\"%s\",\"%s\",%.6f\n"
                  % (step, step * 2, k, p, pk, pp, "', '".join(names[i] for i in c),
                     ";".join("%.4f" % (r[1] or 0) for r in real),
                     ";".join("%.6f" % (r[0] or 0) for r in real), anchor_k))
        out.flush()
        state = rebuild(state, b)
finally:
    out.close()
    open(SETBURN, "w").write(orig)
    print("\nSetBurnup.c2m 已还原；结果写在 ai_loop30_v3.csv")
