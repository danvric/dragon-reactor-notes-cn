#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
dump_state.py  —— 放在 Donjon 根目录，输出也全部写在 Donjon 根目录
目的：把跑完一步后的 4560 个棒束燃耗(BURN-INST)和棒束功率(BUND-PW)导出。
自带诊断：DECKMARK 探针 + 定位 ECHO 到底写到哪个文件 + 打印最近改动的文件。
"""
import os, re, time, subprocess, glob

ROOT = os.getcwd() if os.path.exists(os.path.join(os.getcwd(), "rdonjon")) \
       else "/mnt/e/Programming/Ubuntu22/Version5.0/Donjon"
DECK_A = os.path.join(ROOT, "data", "Candu6.x2m")   # 你原来用的位置
DECK_B = os.path.join(ROOT, "Candu6.x2m")           # 以防 rdonjon 读根目录
RESULT = os.path.join(ROOT, "Linux_x86_64", "Candu6.result")

CHANNELS = ["Q12", "O01", "D15", "M02"]
NCH, NB, NTOT = 380, 12, 4560

HEAD = """PROCEDURE assertS SetModel SetReflPro SetDevPro
          SetFuelMap SetBurnup SetDevice SetDetect ;
LINKED_LIST GEOM MATEX TRACK DEVICE MACRO FMAP NEWFLUX
            MACROFUEL MACROFUEL2 MACRO3 SYSTEM FLUX POWER DETECT ;
MODULE DSET: CRE: MACINI: TRIVAT: TRIVAA: NEWMAC: DETECT:
       FLUD: FLPOW: TINST: DELETE: GREP: END:   ;
REAL Keff ;
REAL BV ;
REAL BP ;
INTEGER MaxR := 30000 ;
INTEGER i ;
ECHO "DECKMARK-START-777" ;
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
"""

REFUEL = "".join("          REFUEL CHAN %s  8\n" % ch for ch in CHANNELS)

MID = """          TIME 2.7 DAY  ;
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

DUMP_LOOP = """* --- dump BURN-INST / BUND-PW ---
ECHO "DECKMARK-DUMP-888" ;
i := 1 ;
WHILE i 4561 < DO
  GREP: FMAP :: GETVAL 'BURN-INST' i >>BV<< ;
  GREP: FMAP :: GETVAL 'BUND-PW' i >>BP<< ;
  ECHO "BVI " i ;
  ECHO "BVB " BV ;
  ECHO "BVP " BP ;
  EVALUATE i := i 1 + ;
ENDWHILE ;
"""

def dump_unrolled():
    s = "* --- dump (unrolled) ---\nECHO \"DECKMARK-DUMP-888\" ;\n"
    for k in range(1, NTOT + 1):
        s += ("GREP: FMAP :: GETVAL 'BURN-INST' %d >>BV<< ;\n"
              "GREP: FMAP :: GETVAL 'BUND-PW' %d >>BP<< ;\n"
              "ECHO \"BVI %d\" ;\n"
              "ECHO \"BVB \" BV ;\n"
              "ECHO \"BVP \" BP ;\n") % (k, k, k)
    return s

TAIL = """SYSTEM MATEX TRACK MACRO MACROFUEL MACROFUEL2 GEOM DETECT
FMAP := DELETE: SYSTEM MATEX TRACK MACRO MACROFUEL MACROFUEL2 DETECT GEOM FMAP ;
GREP: FLUX :: GETVAL "K-EFFECTIVE" 1 >>Keff<< ;
ECHO "K-EFFECTIVE: " Keff ;
ECHO "DECKMARK-END-999" ;
END: ;
QUIT .
"""

def build(unrolled):
    return HEAD + REFUEL + MID + (dump_unrolled() if unrolled else DUMP_LOOP) + TAIL

def run(text, tag):
    for p in (DECK_A, DECK_B):
        with open(p, "w") as f:
            f.write(text)
    if os.path.exists(RESULT):
        os.remove(RESULT)
    log = os.path.join(ROOT, "dump_run_%s.log" % tag)
    t0 = time.time()
    with open(log, "w") as lg:
        rc = subprocess.run(["./rdonjon", "Candu6.x2m"], cwd=ROOT,
                            stdout=lg, stderr=subprocess.STDOUT).returncode
    dt = time.time() - t0
    txt = ""
    if os.path.exists(RESULT):
        txt += open(RESULT, errors="ignore").read()
    txt += "\n" + open(log, errors="ignore").read()
    return rc, dt, txt, t0, log

def parse(text):
    bv, bp, cur = {}, {}, None
    for line in text.splitlines():
        s = line.strip()
        m = re.search(r"BVI\s*(\d+)", s)
        if m and s.upper().startswith(("BVI", ">BVI")):
            cur = int(m.group(1)); continue
        m = re.search(r"BVB\s*([-+]?[0-9]*\.?[0-9]+(?:[EeDd][-+]?\d+)?)", s)
        if m and cur is not None:
            bv[cur] = float(m.group(1).replace("D", "E").replace("d", "e")); continue
        m = re.search(r"BVP\s*([-+]?[0-9]*\.?[0-9]+(?:[EeDd][-+]?\d+)?)", s)
        if m and cur is not None:
            bp[cur] = float(m.group(1).replace("D", "E").replace("d", "e"))
    return bv, bp

def diagnose(text, t0, rep):
    rep.append("探针：DECKMARK-START-777 %s / DUMP-888 %s / END-999 %s" % (
        "出现" if "DECKMARK-START-777" in text else "未出现",
        "出现" if "DECKMARK-DUMP-888" in text else "未出现",
        "出现" if "DECKMARK-END-999" in text else "未出现"))
    for k in ("BVI", "BVB", "BURN-INST", "GREP", "ECHO"):
        rep.append("含 %-9s 的行数 = %d" % (k, len([l for l in text.splitlines() if k in l])))
    rep.append("--- 最近 2 分钟内被写过的文件 ---")
    for p in sorted(glob.glob(os.path.join(ROOT, "*")) + glob.glob(os.path.join(ROOT, "Linux_x86_64", "*"))):
        try:
            if os.path.isfile(p) and os.path.getmtime(p) > t0 - 5:
                rep.append("  %8d B  %s" % (os.path.getsize(p), os.path.relpath(p, ROOT)))
        except OSError:
            pass
    rep.append("--- log 末尾 12 行 ---")
    return rep

def main():
    rep = []
    rc, dt, text, t0, log = run(build(False), "loop")
    bv, bp = parse(text)
    rep.append("== 第 1 次（WHILE 循环写法）exit=%d  %.1f s  取到 %d 个" % (rc, dt, len(bv)))
    if len(bv) != NTOT:
        rep = diagnose(text, t0, rep)
        rep.append("\n== 第 2 次（逐条展开写法）")
        rc, dt, text, t0, log = run(build(True), "unrolled")
        bv, bp = parse(text)
        rep.append("exit=%d  %.1f s  取到 %d 个" % (rc, dt, len(bv)))
        if len(bv) != NTOT:
            rep = diagnose(text, t0, rep)
            rep += [l.rstrip() for l in open(log, errors="ignore").read().splitlines()[-12:]]
            rep.append("\n日志文件：dump_run_unrolled.log")

    if len(bv) == NTOT:
        avg = sum(bv.values()) / NTOT
        listed = re.findall(r"AVERAGE BURN UP AFTER\s*=\s*([0-9.]+)", text)
        rep.append("4560 燃耗均值 = %.3f ，DONJON 报的 AFTER = %s" % (avg, listed[-1] if listed else "无"))
        rep.append("min=%.1f max=%.1f" % (min(bv.values()), max(bv.values())))
        for ch, idx in (("Q12", 287), ("O01", 235)):
            off = (idx - 1) * NB + 1
            rep.append("%s(索引%d起) %s" % (ch, off,
                " ".join("%.1f" % bv.get(off + j, -1) for j in range(NB))))
        def w5(d, name):
            ks = sorted(d)
            with open(os.path.join(ROOT, name), "w") as f:
                for s in range(0, len(ks), 5):
                    f.write("  " + "  ".join("%11.5f" % d[k] for k in ks[s:s+5]) + "\n")
        w5(bv, "step1_burnup.txt"); w5(bp, "step1_bundpw.txt")
        rep.append("已写出 step1_burnup.txt / step1_bundpw.txt（都在 Donjon 根目录）")

    out = "\n".join(rep)
    open(os.path.join(ROOT, "dump_summary.txt"), "w").write(out + "\n")
    print(out)

if __name__ == "__main__":
    main()
