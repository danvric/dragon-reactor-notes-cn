#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
verify_restart.py
A：一次 deck 里连跑两步（真实基准，内部自己续算）
B：把第1步结束时的 4560 燃耗/功率写回 SetBurnup.c2m，只跑第2步（无历史重放）
两者末尾的 Keff / PPF 应当一致。
跑完自动把 SetBurnup.c2m 还原成原样。
"""
import os, re, time, subprocess, shutil

ROOT = os.getcwd() if os.path.exists(os.path.join(os.getcwd(), "rdonjon")) \
       else "/mnt/e/Programming/Ubuntu22/Version5.0/Donjon"
DECK     = os.path.join(ROOT, "data", "Candu6.x2m")
RESULT   = os.path.join(ROOT, "Linux_x86_64", "Candu6.result")
SETBURN  = os.path.join(ROOT, "data", "Candu6_proc", "SetBurnup.c2m")
ORIG_BAK = os.path.join(ROOT, "SetBurnup_orig.c2m")

STEP1 = ["Q12", "O01", "D15", "M02"]
STEP2 = ["K12", "H05", "B08", "N02"]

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
    with open(os.path.join(ROOT, "verify_%s.log" % tag), "w") as lg:
        subprocess.run(["./rdonjon", "Candu6.x2m"], cwd=ROOT,
                       stdout=lg, stderr=subprocess.STDOUT)
    dt = time.time() - t0
    txt = open(RESULT, errors="ignore").read() if os.path.exists(RESULT) else ""
    return txt, dt

def metrics(txt):
    k = None
    for p in reversed([m.start() for m in re.finditer("K-EFFECTIVE", txt)]):
        m = re.search(r"[0-9]*\.[0-9]+(?:[Ee][-+]?\d+)?", txt[p:p + 140])
        if m:
            k = float(m.group(0)); break
    p2 = None
    for m in re.finditer(r"MAX/AVG\s*=\s*([0-9.]+)", txt):
        p2 = float(m.group(1))
    return k, p2

def rebuild(text, bvals, pvals):
    L = text.split("\n")
    ib = next(i for i, l in enumerate(L) if l.strip().startswith("INST-BVAL"))
    ip = next(i for i, l in enumerate(L) if l.strip().startswith("BUNDLE-POW"))
    ep = ip + 1
    while ";" not in L[ep]:
        ep += 1
    def rows(vals, semi):
        r = []
        for s in range(0, len(vals), 5):
            r.append("  " + "".join("%12.5f" % x for x in vals[s:s + 5]))
        if semi:
            r[-1] += "    ;"
        return r
    return "\n".join(L[:ib + 1] + rows(bvals, False) + L[ip:ip + 1] + rows(pvals, True) + L[ep + 1:])

bv = [float(x) for x in open(os.path.join(ROOT, "step1_burnup.txt")).read().split()]
bp = [float(x) for x in open(os.path.join(ROOT, "step1_bundpw.txt")).read().split()]
print("读入状态：燃耗 %d 个，功率 %d 个" % (len(bv), len(bp)))

orig = open(SETBURN).read()
if not os.path.exists(ORIG_BAK):
    shutil.copy(SETBURN, ORIG_BAK)
print("原文件已备份到 SetBurnup_orig.c2m")

newfile = rebuild(orig, bv, bp)
open(os.path.join(ROOT, "SetBurnup_step1.c2m"), "w").write(newfile)

try:
    print("\n[A] 连跑两步（基准）")
    txtA, dtA = run(HEAD + step_block(STEP1) + step_block(STEP2) + MID + TAIL, "A")
    kA, pA = metrics(txtA)
    print("    用时 %.1fs   Keff=%s  PPF=%s" % (dtA, kA, pA))

    print("\n[B] 写回状态后续算第二步（无历史重放）")
    open(SETBURN, "w").write(newfile)
    txtB, dtB = run(HEAD + step_block(STEP2) + MID + TAIL, "B")
    kB, pB = metrics(txtB)
    print("    用时 %.1fs   Keff=%s  PPF=%s" % (dtB, kB, pB))
finally:
    open(SETBURN, "w").write(orig)
    print("\nSetBurnup.c2m 已还原为原始版本")

for nm, t in (("A", txtA), ("B", txtB)):
    print("%s 的 AVERAGE BURN UP AFTER：%s" % (nm, re.findall(r"AVERAGE BURN UP AFTER\s*=\s*([0-9.]+)", t)))
    print("   含 BURN UP 的行：%s" % [l.strip()[:80] for l in t.splitlines() if "BURN UP" in l][:4])
print("\n=== 结论 ===")
if kA and kB:
    print("Keff：A=%.6f  B=%.6f  Δ=%.6f" % (kA, kB, kB - kA))
    if pA and pB:
        print("PPF ：A=%.4f  B=%.4f  Δ=%.4f" % (pA, pB, pB - pA))
    ok = abs(kB - kA) < 1e-4 and (pA is None or abs(pB - pA) < 5e-3)
    print("判定：" + ("通过 —— 状态续算与连跑两步等价" if ok else "不通过 —— 需要补别的状态记录"))
else:
    for name, t in (("A", txtA), ("B", txtB)):
        print("%s 没解析到 Keff，含 K-EFFECTIVE 的行：" % name)
        print("\n".join([l for l in t.splitlines() if "K-EFFECTIVE" in l][-4:]))
        print("%s 含 MAX/AVG 的行：" % name)
        print("\n".join([l for l in t.splitlines() if "MAX/AVG" in l][-2:]))
