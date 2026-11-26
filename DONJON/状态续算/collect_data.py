#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""collect_data.py —— 每步在同一状态上真算 4 个候选，采集 (状态, 候选) -> (Keff, PPF) 真样本。
产出：samples.csv（样本表）、states.npz（每步起始状态的 4560 燃耗）、traj4.csv（实际走过的轨迹）"""
import os, re, json, time, random, subprocess, shutil
import numpy as np

ROOT = os.getcwd() if os.path.exists(os.path.join(os.getcwd(), "rdonjon")) \
       else "/mnt/e/Programming/Ubuntu22/Version5.0/Donjon"
DECK    = os.path.join(ROOT, "data", "Candu6.x2m")
RESULT  = os.path.join(ROOT, "Linux_x86_64", "Candu6.result")
SETBURN = os.path.join(ROOT, "data", "Candu6_proc", "SetBurnup.c2m")
BAK     = os.path.join(ROOT, "SetBurnup_orig.c2m")
NAMES   = os.path.join(ROOT, "channels_list.txt")
NTOT, NCH, NB, K = 4560, 380, 12, 4
NSTEP, M = 30, 4
random.seed(20261126)

names = [l.strip() for l in open(NAMES) if l.strip()]
orig = open(BAK).read() if os.path.exists(BAK) else open(SETBURN).read()
if not os.path.exists(BAK):
    shutil.copy(SETBURN, BAK)

def parse_vals(text):
    L = text.split("\n")
    ib = next(i for i, l in enumerate(L) if l.strip().startswith("INST-BVAL"))
    ip = next(i for i, l in enumerate(L) if l.strip().startswith("BUNDLE-POW"))
    return [float(x) for x in " ".join(L[ib + 1:ip]).replace(";", " ").split()[:NTOT]]

def rebuild(text, vals):
    L = text.split("\n")
    ib = next(i for i, l in enumerate(L) if l.strip().startswith("INST-BVAL"))
    ip = next(i for i, l in enumerate(L) if l.strip().startswith("BUNDLE-POW"))
    rows = ["  " + "".join("%12.5f" % x for x in vals[s:s + 5])
            for s in range(0, len(vals), 5)]
    return "\n".join(L[:ib + 1] + rows + L[ip:])

def chan_mean(vals):
    return [sum(vals[(c - 1) + 380 * j] for j in range(NB)) / NB for c in range(1, NCH + 1)]

HEAD = open(os.path.join(ROOT, "collect_head.tmp")).read() if False else """PROCEDURE assertS SetModel SetReflPro SetDevPro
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
    t0 = time.time()
    subprocess.run(["./rdonjon", "Candu6.x2m"], cwd=ROOT,
                   stdout=open(os.path.join(ROOT, "cd_%s.log" % tag), "w"),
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
    return k, pv, ([d[j] for j in range(1, NTOT + 1)] if len(d) == NTOT else None), time.time() - t0

def make_candidates(cm, step):
    order = sorted(range(1, NCH + 1), key=lambda c: -cm[c - 1])
    c0 = order[:K]                                     # 最该换的料
    c1 = random.sample(order[:8], K)                   # 前 8 里随机
    half = order[:NCH // 2]
    c2 = random.sample(half, K)                        # 燃耗中上的一半里随机
    c3 = random.sample(range(1, NCH + 1), K)           # 全堆随机
    return [[names[c - 1] for c in s] for s in (c0, c1, c2, c3)]

samples = open(os.path.join(ROOT, "samples.csv"), "w")
samples.write("step,cand,chan1,chan2,chan3,chan4,Re_Keff,Re_PPF\n")
traj = open(os.path.join(ROOT, "traj4.csv"), "w")
traj.write("Step,Day,Real_Keff,Real_PPF,Channels\n")
states = {}

state = orig
t_all = time.time()
try:
    for step in range(1, NSTEP + 1):
        cm = chan_mean(parse_vals(state))
        states["s%02d" % step] = np.array(parse_vals(state), dtype=np.float32)
        cands = make_candidates(cm, step)
        out = []
        for ci, ch in enumerate(cands):
            open(SETBURN, "w").write(state)
            k, p, b, dt = run(ch, "s%02d_c%d" % (step, ci))
            out.append((ch, k, p, b))
            samples.write("%d,%d,%s,%.7f,%.4f\n" % (step, ci, ",".join(ch), k, p))
        best = min(out, key=lambda x: (x[2] if x[1] > 0.999 else 9 + x[2]))
        print("step%02d Keff %.7f->%.7f PPF %.4f (候选 %s) 选 %s  %.0fs"
              % (step, out[0][1], best[1], best[2],
                 "/".join("%.2f" % x[2] for x in out), " ".join(best[0]), time.time() - t_all))
        traj.write("%d,%d,%.7f,%.4f,\"['%s']\"\n" % (step, step * 2, best[1], best[2], "', '".join(best[0])))
        state = rebuild(state, best[3])
        samples.flush()
finally:
    samples.close(); traj.close()
    np.savez_compressed(os.path.join(ROOT, "states.npz"), **states)
    open(SETBURN, "w").write(orig)
    print("\nSetBurnup.c2m 已还原")

print("样本 %d 条（%d 步 × %d 候选），已写出 samples.csv / states.npz / traj4.csv，总用时 %.1f 分钟"
      % (NSTEP * M, NSTEP, M, (time.time() - t_all) / 60))
