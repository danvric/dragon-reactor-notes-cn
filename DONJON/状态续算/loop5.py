#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""loop5.py —— 连续 5 步：状态续算 vs 单 deck 连跑，比对 Keff/PPF/全部 4560 燃耗。"""
import os, re, time, subprocess, shutil

ROOT = os.getcwd() if os.path.exists(os.path.join(os.getcwd(), "rdonjon")) \
       else "/mnt/e/Programming/Ubuntu22/Version5.0/Donjon"
DECK    = os.path.join(ROOT, "data", "Candu6.x2m")
RESULT  = os.path.join(ROOT, "Linux_x86_64", "Candu6.result")
SETBURN = os.path.join(ROOT, "data", "Candu6_proc", "SetBurnup.c2m")
BAK     = os.path.join(ROOT, "SetBurnup_orig.c2m")
NTOT    = 4560

SETS = [["Q12", "O01", "D15", "M02"],
        ["K12", "H05", "B08", "N02"],
        ["L07", "F03", "C09", "P11"],
        ["J14", "G06", "E10", "M15"],
        ["F05", "N08", "A13", "O05"]]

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
    s = "FMAP := TINST: FMAP ::\n          EDIT 0\n          TIME 0.2 DAY\n"
    for c in chans:
        s += "          REFUEL CHAN %s  8\n" % c
    return s + "          TIME 2.7 DAY  ;\n"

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
    with open(os.path.join(ROOT, "loop5_%s.log" % tag), "w") as lg:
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

orig = open(BAK).read() if os.path.exists(BAK) else open(SETBURN).read()
if not os.path.exists(BAK):
    shutil.copy(SETBURN, BAK)
open(SETBURN, "w").write(orig)

print("[基准] 一个 deck 连跑 5 步 …")
tc, dtc = run(HEAD + "".join(step_block(s) for s in SETS) + MID + DUMP + TAIL, "chain")
kc, pc = metrics(tc); cb = burnups(tc)
print("       用时 %.1fs  Keff=%s  PPF=%s  导出燃耗 %d 个" % (dtc, kc, pc, len(cb)))

print("[续算] 每步单独跑一次 …")
state, times, rows, last_b = orig, [], [], None
try:
    for i, chans in enumerate(SETS, 1):
        open(SETBURN, "w").write(state)
        t, dt = run(HEAD + step_block(chans) + MID + DUMP + TAIL, "p%d" % i)
        k, p = metrics(t); b = burnups(t)
        times.append(dt); last_b = b
        mean = sum(b.values()) / len(b) if b else 0
        print("   step%d  用时 %.1fs  Keff=%s  PPF=%s  燃耗均值=%.1f  通道=%s"
              % (i, dt, k, p, mean, ",".join(chans)))
        rows.append((k, p, mean, len(b)))
        state = rebuild(orig, [b[j] for j in range(1, NTOT + 1)])
finally:
    open(SETBURN, "w").write(orig)
    print("SetBurnup.c2m 已还原")

print("\n=== 比对（第 5 步结束状态）===")
kk, pp, mm, nn = rows[-1]
print("Keff：基准 %.7f   续算 %.7f   Δ=%.2e" % (kc, kk, kk - kc))
print("PPF ：基准 %.4f   续算 %.4f   Δ=%.4f" % (pc, pp, pp - pc))
diff = [abs(cb[j] - last_b[j]) for j in range(1, NTOT + 1)]
print("4560 个燃耗：最大偏差 %.3f MWd/t，平均偏差 %.3f MWd/t"
      % (max(diff), sum(diff) / len(diff)))
print("每步用时：%s 秒（总 %.1f 秒）" % (["%.1f" % x for x in times], sum(times)))
