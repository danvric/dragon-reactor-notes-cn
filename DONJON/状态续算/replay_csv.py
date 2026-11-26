#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
replay_csv.py  N
把 optimization_history_closedloop.csv 里的通道序列逐步回放（状态续算，0.8+1.2 天/步），
与 CSV 里记录的 Real_Keff / Real_PPF 逐行比对。
"""
import os, re, sys, csv, time, ast, subprocess, shutil

ROOT = os.getcwd() if os.path.exists(os.path.join(os.getcwd(), "rdonjon")) \
       else "/mnt/e/Programming/Ubuntu22/Version5.0/Donjon"
DECK    = os.path.join(ROOT, "data", "Candu6.x2m")
RESULT  = os.path.join(ROOT, "Linux_x86_64", "Candu6.result")
SETBURN = os.path.join(ROOT, "data", "Candu6_proc", "SetBurnup.c2m")
BAK     = os.path.join(ROOT, "SetBurnup_orig.c2m")
CSV     = os.path.join(ROOT, "optimization_history_closedloop.csv")
NTOT    = 4560
N       = int(sys.argv[1]) if len(sys.argv) > 1 else 20
T1, T2  = 0.8, 1.2

if not os.path.exists(CSV):
    sys.exit("没找到 optimization_history_closedloop.csv，请先复制到 " + ROOT)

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

def step_block(chans):
    s = "FMAP := TINST: FMAP ::\n          EDIT 0\n          TIME %.1f DAY\n" % T1
    for c in chans:
        s += "          REFUEL CHAN %s  8\n" % c
    return s + "          TIME %.1f DAY  ;\n" % T2

MID = """
LINKED_LIST CPOREFL ;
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

DUMP = "".join("GREP: FMAP :: GETVAL 'BURN-INST' %d >>BV<< ;\n"
               "ECHO \"BVB %d \" BV ;\n" % (k, k) for k in range(1, NTOT + 1))

TAIL = """SYSTEM MATEX TRACK MACRO MACROFUEL MACROFUEL2 GEOM DETECT
FMAP := DELETE: SYSTEM MATEX TRACK MACRO MACROFUEL MACROFUEL2 DETECT GEOM FMAP ;
GREP: FLUX :: GETVAL "K-EFFECTIVE" 1 >>Keff<< ;
ECHO "K-EFFECTIVE: " Keff ;
END: ;
QUIT .
"""

def run(deck, tag):
    for p in (DECK, os.path.join(ROOT, "Candu6.x2m")):
        open(p, "w").write(deck)
    if os.path.exists(RESULT):
        os.remove(RESULT)
    t0 = time.time()
    with open(os.path.join(ROOT, "replay_%s.log" % tag), "w") as lg:
        subprocess.run(["./rdonjon", "Candu6.x2m"], cwd=ROOT, stdout=lg, stderr=subprocess.STDOUT)
    txt = open(RESULT, errors="ignore").read() if os.path.exists(RESULT) else ""
    return txt, time.time() - t0

def metrics(t):
    k = None
    for p in reversed([m.start() for m in re.finditer("K-EFFECTIVE", t)]):
        m = re.search(r"[0-9]*\.[0-9]+(?:[Ee][-+]?\d+)?", t[p:p + 140])
        if m:
            k = float(m.group(0)); break
    p2 = None
    for m in re.finditer(r"MAX/AVG\s*=\s*([0-9.]+)", t):
        p2 = float(m.group(1))
    return k, p2

def burnups(t):
    d = {}
    for l in t.splitlines():
        m = re.search(r">\|\s*BVB\s+(\d+)\s+([-+]?[0-9.]+(?:[eE][-+]?\d+)?)", l)
        if m:
            d[int(m.group(1))] = float(m.group(2))
    return d

def rebuild(text, vals):
    L = text.split("\n")
    ib = next(i for i, l in enumerate(L) if l.strip().startswith("INST-BVAL"))
    ip = next(i for i, l in enumerate(L) if l.strip().startswith("BUNDLE-POW"))
    rows = ["  " + "".join("%12.5f" % x for x in vals[s:s + 5])
            for s in range(0, len(vals), 5)]
    return "\n".join(L[:ib + 1] + rows + L[ip:])

rows = list(csv.DictReader(open(CSV)))[:N]
orig = open(BAK).read() if os.path.exists(BAK) else open(SETBURN).read()
if not os.path.exists(BAK):
    shutil.copy(SETBURN, BAK)

print("回放 %d 步（%.1f + %.1f 天/步）..." % (N, T1, T2))
state = orig
res = []
t_all = time.time()
try:
    for r in rows:
        chans = ast.literal_eval(r["Channels"])
        open(SETBURN, "w").write(state)
        t, dt = run(HEAD + step_block(chans) + MID + DUMP + TAIL, r["Day"])
        k, p = metrics(t); b = burnups(t)
        res.append((r["Day"], float(r["Real_Keff"]), float(r["Real_PPF"]), k, p, dt, chans, len(b)))
        state = rebuild(orig, [b[j] for j in range(1, NTOT + 1)])
finally:
    open(SETBURN, "w").write(orig)
    print("SetBurnup.c2m 已还原\n")

print("Day | CSV_Keff  回放_Keff  Δ      | CSV_PPF 回放_PPF Δ     | 秒")
for d, ck, cp, k, p, dt, ch, nb in res:
    print("%3s | %.7f %.7f %+.1e | %.4f %.4f %+.4f | %.1f%s"
          % (d, ck, k or 0, (k or 0) - ck, cp, p or 0, (p or 0) - cp, dt,
             "" if nb == NTOT else "  [燃耗%d个!]" % nb))
dk = max(abs(k - ck) for d, ck, cp, k, p, dt, ch, nb in res if k)
dp = max(abs(p - cp) for d, ck, cp, k, p, dt, ch, nb in res if p)
print("\n最大 |ΔKeff| = %.2e   最大 |ΔPPF| = %.4f   总用时 %.1f 秒（平均 %.1f 秒/步）"
      % (dk, dp, time.time() - t_all, (time.time() - t_all) / len(res)))
print("判定：" + ("复现成功" if dk < 1e-5 and dp < 1e-3 else "未完全复现，看上面哪一行开始偏"))
