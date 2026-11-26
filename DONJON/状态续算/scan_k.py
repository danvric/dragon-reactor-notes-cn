#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scan_k.py —— 同一换料率连跑 2 步（2 天/步），看 Keff 每步变化，找出平衡换料率。
通道策略：每步取通道平均燃耗最高的 k 个（最该换的料）。"""
import os, re, time, subprocess, shutil

ROOT = os.getcwd() if os.path.exists(os.path.join(os.getcwd(), "rdonjon")) \
       else "/mnt/e/Programming/Ubuntu22/Version5.0/Donjon"
DECK    = os.path.join(ROOT, "data", "Candu6.x2m")
RESULT  = os.path.join(ROOT, "Linux_x86_64", "Candu6.result")
SETBURN = os.path.join(ROOT, "data", "Candu6_proc", "SetBurnup.c2m")
BAK     = os.path.join(ROOT, "SetBurnup_orig.c2m")
NAMES   = os.path.join(ROOT, "channels_list.txt")
NTOT, NCH, NB = 4560, 380, 12
KS = [4, 8, 12, 16]

names = [l.strip() for l in open(NAMES) if l.strip()]
orig = open(BAK).read() if os.path.exists(BAK) else open(SETBURN).read()
if not os.path.exists(BAK):
    shutil.copy(SETBURN, BAK)

def parse_vals(text):
    L = text.split("\n")
    ib = next(i for i, l in enumerate(L) if l.strip().startswith("INST-BVAL"))
    ip = next(i for i, l in enumerate(L) if l.strip().startswith("BUNDLE-POW"))
    nums = " ".join(L[ib + 1:ip]).replace(";", " ").split()
    return [float(x) for x in nums[:NTOT]]

def rebuild(text, vals):
    L = text.split("\n")
    ib = next(i for i, l in enumerate(L) if l.strip().startswith("INST-BVAL"))
    ip = next(i for i, l in enumerate(L) if l.strip().startswith("BUNDLE-POW"))
    rows = ["  " + "".join("%12.5f" % x for x in vals[s:s + 5])
            for s in range(0, len(vals), 5)]
    return "\n".join(L[:ib + 1] + rows + L[ip:])

def chan_mean(vals):
    return [sum(vals[(c - 1) + 380 * j] for j in range(NB)) / NB for c in range(1, NCH + 1)]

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
    t0 = time.time()
    subprocess.run(["./rdonjon", "Candu6.x2m"], cwd=ROOT,
                   stdout=open(os.path.join(ROOT, "scan_%s.log" % tag), "w"),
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
    return k, pv, [d[j] for j in range(1, NTOT + 1)] if len(d) == NTOT else None, time.time() - t0

print("起始状态 Keff 由第一步给出（k=4 那行）")
print("\nk  | step1_Keff step2_Keff  ΔKeff/步   | PPF1  PPF2 | 秒/步 | 通道")
res = []
try:
    for kk in KS:
        state = orig
        ks, ps, dts = [], [], []
        chans_used = None
        for i in (1, 2):
            open(SETBURN, "w").write(state)
            cm = chan_mean(parse_vals(state))
            chans = [names[c - 1] for c in sorted(range(1, NCH + 1), key=lambda c: -cm[c - 1])[:kk]]
            if i == 1:
                chans_used = chans
            k, p, b, dt = run(chans, "k%d_s%d" % (kk, i))
            ks.append(k); ps.append(p); dts.append(dt)
            if b is None:
                print("!! k=%d 第%d步 没取到燃耗" % (kk, i)); break
            state = rebuild(state, b)
        res.append((kk, ks, ps, dts, chans_used))
        print("%2d | %.7f %.7f  %+.2e | %.4f %.4f | %.1f | %s"
              % (kk, ks[0], ks[1], ks[1] - ks[0], ps[0], ps[1], sum(dts) / 2, " ".join(chans_used)))
finally:
    open(SETBURN, "w").write(orig)
    print("\nSetBurnup.c2m 已还原")

print("\n=== 平衡换料率估计 ===")
pts = [(r[0], r[1][1] - r[1][0]) for r in res if len(r[1]) == 2]
if len(pts) >= 2:
    for i in range(len(pts) - 1):
        (k1, s1), (k2, s2) = pts[i], pts[i + 1]
        if s1 * s2 < 0:
            kstar = k1 + (k2 - k1) * (-s1) / (s2 - s1)
            print("Keff 每步增量为 0 的换料率 ≈ 每 2 天 %.1f 个通道（在 k=%d 和 k=%d 之间）"
                  % (kstar, k1, k2))
    print("斜率：%s" % ", ".join("k=%d:%+.2e" % p for p in pts))
else:
    print("斜率全为同号，看数值大小判断方向")
