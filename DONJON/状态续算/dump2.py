#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
dump2.py —— 每个值只占 2 条指令，绕开 CLE-2000 的 9999 条指令上限。
燃耗跑一次、功率跑一次，脚本自动完成并自检。全部文件在 Donjon 根目录。
"""
import os, re, time, subprocess

ROOT = os.getcwd() if os.path.exists(os.path.join(os.getcwd(), "rdonjon")) \
       else "/mnt/e/Programming/Ubuntu22/Version5.0/Donjon"
DECK   = os.path.join(ROOT, "data", "Candu6.x2m")
RESULT = os.path.join(ROOT, "Linux_x86_64", "Candu6.result")

CHANNELS = ["Q12", "O01", "D15", "M02"]
NB, NTOT = 12, 4560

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
FMAP := TINST: FMAP ::
          EDIT 0
          TIME 0.2 DAY
""" + "".join("          REFUEL CHAN %s  8\n" % c for c in CHANNELS) + """          TIME 2.7 DAY  ;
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

TAIL = """SYSTEM MATEX TRACK MACRO MACROFUEL MACROFUEL2 GEOM DETECT
FMAP := DELETE: SYSTEM MATEX TRACK MACRO MACROFUEL MACROFUEL2 DETECT GEOM FMAP ;
GREP: FLUX :: GETVAL "K-EFFECTIVE" 1 >>Keff<< ;
ECHO "K-EFFECTIVE: " Keff ;
END: ;
QUIT .
"""

REC = {"B": ("BURN-INST", "BVB"), "P": ("BUND-PW", "BVP")}

def build(kind, lo, hi):
    rec, tag = REC[kind]
    s = ""
    for k in range(lo, hi + 1):
        s += ("GREP: FMAP :: GETVAL '%s' %d >>BV<< ;\n"
              "ECHO \"%s %d \" BV ;\n") % (rec, k, tag, k)
    return HEAD + s + TAIL

PAT = {"B": re.compile(r">\|\s*BVB\s+(\d+)\s+([-+]?[0-9.]+(?:[eE][-+]?\d+)?)"),
       "P": re.compile(r">\|\s*BVP\s+(\d+)\s+([-+]?[0-9.]+(?:[eE][-+]?\d+)?)")}

def run_chunk(kind, lo, hi):
    deck = build(kind, lo, hi)
    for p in (DECK, os.path.join(ROOT, "Candu6.x2m")):
        with open(p, "w") as f:
            f.write(deck)
    if os.path.exists(RESULT):
        os.remove(RESULT)
    t0 = time.time()
    with open(os.path.join(ROOT, "dump2_%s_%d_%d.log" % (kind, lo, hi)), "w") as lg:
        rc = subprocess.run(["./rdonjon", "Candu6.x2m"], cwd=ROOT,
                            stdout=lg, stderr=subprocess.STDOUT).returncode
    dt = time.time() - t0
    txt = open(RESULT, errors="ignore").read() if os.path.exists(RESULT) else ""
    out = {}
    for l in txt.splitlines():
        m = PAT[kind].search(l)
        if m:
            out[int(m.group(1))] = float(m.group(2))
    print("  [%s] 索引 %d~%d  exit=%d  %.1fs  取到 %d 个" % (kind, lo, hi, rc, dt, len(out)))
    return out, txt

def collect(kind):
    plans = [[(1, NTOT)],
             [(1, 2280), (2281, NTOT)],
             [(1, 1140), (1141, 2280), (2281, 3420), (3421, NTOT)]]
    txt = ""
    for plan in plans:
        got = {}
        for a, b in plan:
            o, t = run_chunk(kind, a, b)
            got.update(o); txt += t
        if len(got) == NTOT:
            return got, txt
        print("  -> 只拿到 %d 个，改用更小的分块" % len(got))
    return got, txt

def w5(d, name):
    ks = sorted(d)
    with open(os.path.join(ROOT, name), "w") as f:
        for s in range(0, len(ks), 5):
            f.write("  " + "  ".join("%11.5f" % d[k] for k in ks[s:s + 5]) + "\n")

print("1/2 导出 4560 个棒束燃耗 BURN-INST")
bv, t1 = collect("B")
print("2/2 导出 4560 个棒束功率 BUND-PW")
bp, t2 = collect("P")

print("\n=== 自检 ===")
print("燃耗 %d 个，功率 %d 个" % (len(bv), len(bp)))
if len(bv) == NTOT:
    avg = sum(bv.values()) / NTOT
    listed = re.findall(r"AVERAGE BURN UP AFTER\s*=\s*([0-9.]+)", t1)
    print("4560 燃耗均值 = %.4f    DONJON 报的 AFTER = %s" % (avg, listed[-1] if listed else "无"))
    print("燃耗 min=%.1f max=%.1f" % (min(bv.values()), max(bv.values())))
    for ch, idx in (("Q12", 287), ("O01", 235), ("D15", 44), ("M02", 192)):
        off = (idx - 1) * NB + 1
        print("%s (索引%d起): %s" % (ch, off,
              " ".join("%.1f" % bv.get(off + j, -1) for j in range(NB))))
    w5(bv, "step1_burnup.txt")
if len(bp) == NTOT:
    print("功率 min=%.1f max=%.1f kW（正常应在 250~800）" % (min(bp.values()), max(bp.values())))
    w5(bp, "step1_bundpw.txt")
if len(bv) == NTOT and len(bp) == NTOT:
    print("已写出 step1_burnup.txt / step1_bundpw.txt（Donjon 根目录）")
else:
    print("!!! 未取全，请把上面几行发我")
