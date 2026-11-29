#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_bug.py 2,10,20 —— 用 dd_restart_evaluator 原来的历史公式复算，与 CSV 比对。"""
import os, re, sys, csv, time, ast, subprocess

ROOT = os.getcwd() if os.path.exists(os.path.join(os.getcwd(), "rdonjon")) \
       else "/mnt/e/Programming/Ubuntu22/Version5.0/Donjon"
DECK   = os.path.join(ROOT, "data", "Candu6.x2m")
RESULT = os.path.join(ROOT, "Linux_x86_64", "Candu6.result")
CSVF   = os.path.join(ROOT, "optimization_history_closedloop.csv")
NS     = [int(x) for x in (sys.argv[1] if len(sys.argv) > 1 else "2,10,20").split(",")]

rows = list(csv.DictReader(open(CSVF)))

HEAD = """PROCEDURE assertS SetModel SetReflPro SetDevPro
          SetFuelMap SetBurnup SetDevice SetDetect ;
LINKED_LIST GEOM MATEX TRACK DEVICE MACRO FMAP NEWFLUX
            MACROFUEL MACROFUEL2 MACRO3 SYSTEM FLUX POWER DETECT ;
MODULE DSET: CRE: MACINI: TRIVAT: TRIVAA: NEWMAC: DETECT:
       FLUD: FLPOW: TINST: DELETE: GREP: END:   ;
REAL Keff ;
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
SYSTEM MATEX TRACK MACRO MACROFUEL MACROFUEL2 GEOM DETECT
FMAP := DELETE: SYSTEM MATEX TRACK MACRO MACROFUEL MACROFUEL2 DETECT GEOM FMAP ;
GREP: FLUX :: GETVAL "K-EFFECTIVE" 1 >>Keff<< ;
ECHO "K-EFFECTIVE: " Keff ;
END: ;
QUIT .
"""

def run(n):
    ref = ""
    for r in rows[:n]:
        ref += "          TIME 0.8 DAY\n"
        for c in ast.literal_eval(r["Channels"]):
            ref += "          REFUEL CHAN %s  8\n" % c
    ref += "          TIME 1.2 DAY\n"
    deck = HEAD + "FMAP := TINST: FMAP  ::\n          EDIT 0\n" + ref + "          ;\n" + MID
    for p in (DECK, os.path.join(ROOT, "Candu6.x2m")):
        open(p, "w").write(deck)
    if os.path.exists(RESULT):
        os.remove(RESULT)
    t0 = time.time()
    subprocess.run(["./rdonjon", "Candu6.x2m"], cwd=ROOT,
                   stdout=open(os.path.join(ROOT, "bug_n%d.log" % n), "w"),
                   stderr=subprocess.STDOUT)
    t = open(RESULT, errors="ignore").read()
    k = None
    for p in reversed([m.start() for m in re.finditer("K-EFFECTIVE", t)]):
        m = re.search(r"[0-9]*\.[0-9]+(?:[Ee][-+]?\d+)?", t[p:p + 140])
        if m:
            k = float(m.group(0)); break
    pp = None
    for m in re.finditer(r"MAX/AVG\s*=\s*([0-9.]+)", t):
        pp = float(m.group(1))
    return k, pp, time.time() - t0

print("步数 | 实际燃烧天数 | CSV_Keff  复算_Keff  Δ      | CSV_PPF 复算_PPF Δ")
for n in NS:
    k, p, dt = run(n)
    r = rows[n - 1]
    print("%3d  | %.1f 天      | %.7f %.7f %+.1e | %.4f %.4f %+.4f   (%.1fs)"
          % (n, 0.8 * n + 1.2, float(r["Real_Keff"]), k or 0, (k or float(r["Real_Keff"])) - float(r["Real_Keff"]),
             float(r["Real_PPF"]), p or 0, (p or float(r["Real_PPF"])) - float(r["Real_PPF"]), dt))
print("\n如果 Δ 都在 1e-6 量级，就确认 CSV 来自这个公式，长周期结果不可用。")
