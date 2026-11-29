#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ai_loop17.py —— v16 的多起点版：规则一字不改，只换每步候选抽样的随机种子。

v16 每步用 Random(step) 抽 1400 组候选，种子只由步号决定，所以一条序列是确定的：
换一个 SEED 就得到另一条"规则相同、路线不同"的序列。跑 N 条，取 PPF 最稳的一条当主结果。
（这是多起点随机搜索，各条之间没有信息交换，不是粒子群/遗传算法。）

用法：python3 -u ai_loop17.py [步数] [常态真算数] [k] [TRIG] [ACCEPT] [起始步] [扩算阈值] [扩算上限] [SEED]
      正式跑：python3 -u ai_loop17.py 180 3 4 1.400 1.400 1 1.385 7 0
输出文件名都带 _s<SEED>，8 条互不覆盖。

以下为 v16 的原始说明（规则部分完全适用，只改了种子与文件名）。
------------------------------------------------------------
ai_loop16.py —— 换料率固定(4通道)，只改"选哪4个通道"
probe_min 决定实验（第122步状态，10 种组合，各真算）：
  最热4 1.4349 / 热5-8 1.4166 / 热9-12 1.4247 / 热13-16 **1.3681** / 混搭 1.4445~1.4571 / 全反 1.4185
  → 冷一点的通道反而把 PPF 压到线内，Keff 只付 1.8e-4（1.0029150 vs 1.0030930）。
  → 病根不在"换多少"，在"总挑最热的换"：每个热通道都是峰源，插新料等于往峰上加料。
v16 三条改动（全部去掉 v13/v15 的降 k 机制）：
  1) 换料率恒定 k=4（与文献口径一致：2 通道/满功率天）
  2) 候选池从"最热前 10"扩到"最热前 30"，代理排序之外强制包含 最热4 / 冷窗(排名8-24) 最优
  3) 常态真算 3 个，最好者 PPF>1.385 时扩到 7 个；判据永远 PPF<=1.400 里取 Keff 最高 —— v14 的修复版（v14 跑废了，诊断见下）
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
用法：python3 -u ai_loop16.py [步数] [常态真算数] [k] [TRIG] [ACCEPT] [起始步] [扩算阈值] [扩算上限]   默认 30 3 4 1.400 1.400 1 1.385 7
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
                   stdout=open(os.path.join(LOG, "a17_s%d_%s.log" % (SEED, tag)), "w"),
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

NSTEP  = int(sys.argv[1]) if len(sys.argv) > 1 else 30
M_REAL = int(sys.argv[2]) if len(sys.argv) > 2 else 3
K_FIX  = int(sys.argv[3]) if len(sys.argv) > 3 else 4
POOL, WINDOW = 30, 6
TRIG   = float(sys.argv[4]) if len(sys.argv) > 4 else 1.400
ACCEPT = float(sys.argv[5]) if len(sys.argv) > 5 else 1.400
EXPAND = float(sys.argv[7]) if len(sys.argv) > 7 else 1.385
EXPAND_N = int(sys.argv[8]) if len(sys.argv) > 8 else 7
SEED = int(sys.argv[9]) if len(sys.argv) > 9 else 0
random.seed(20261130 + SEED)

NSTART = int(sys.argv[6]) if len(sys.argv) > 6 else 1
CKS = os.path.join(ROOT, "states_v17_s%d" % SEED)
os.makedirs(CKS, exist_ok=True)
META = os.path.join(CKS, "meta.csv")

csvp = os.path.join(ROOT, "ai_loop17_s%d.csv" % SEED)
out = open(csvp, "a" if NSTART > 1 else "w")
if NSTART == 1:
    open(META, "w").write("step,prevk,prev_ppf,sec\n")
    out.write("Step,Day,k,PrevK,Real_Keff,Real_PPF,Dis_topk,Dis_cand,Ladder,Channels,Dirs,Cands\n")
state, last, snaps = orig, {}, {}
prev_k, prev_ppf = 4, 1.30
if NSTART > 1:
    ck = os.path.join(CKS, "s%03d.npy" % (NSTART - 1))
    if os.path.exists(ck):
        b0 = np.load(ck)
    else:                                  # 回退：v13 的官方快照（同一初始态、同一前 121 步）
        z = np.load(os.path.join(ROOT, "states_v13.npz"))
        b0 = z["s%02d" % (NSTART - 1)] if "s%02d" % (NSTART - 1) in z else z["s%03d" % (NSTART - 1)]
        print("断点文件不在，改用 states_v13.npz 的 s%d" % (NSTART - 1))
    b0 = np.load(ck) if os.path.exists(ck) else b0
    state = rebuild(orig, b0.astype(float))
    if os.path.exists(META):
        for line in open(META).read().strip().split("\n")[1:]:
            f = line.split(",")
            if int(f[0]) == NSTART - 1:
                prev_k, prev_ppf = int(f[1]), float(f[2])
    print("续跑：从第 %d 步状态起（上一步 k=%d, PPF=%.4f）" % (NSTART - 1, prev_k, prev_ppf))
t0 = time.time()
try:
    for step in range(NSTART, NSTEP + 1):
        v = parse_vals(state)
        A  = np.array([v[(c - 1)::380][4:12].mean() for c in range(1, NCH + 1)])
        Bv = np.array([v[(c - 1)::380][:8].mean()  for c in range(1, NCH + 1)])
        dis = np.maximum(A, Bv)
        sgn = np.where(A >= Bv, 8, -8)
        order = [int(c) for c in np.argsort(-dis)]
        pool = [i for i in order[:POOL] if step - last.get(i, -99) > WINDOW]
        if len(pool) < K_FIX + 3:
            pool = order[:POOL]
        s_topk = float(dis[order[:K_FIX]].sum())

        # 第一级：k=4，与 v11 完全相同的候选与筛选
        combos = [c for c in itertools.combinations(pool, K_FIX) if dis[list(c)].sum() >= 0.72 * s_topk]
        if not combos:
            combos = [tuple(pool[:K_FIX])]
        # 均匀抽样，避免只覆盖"最热那几个"（这是 v11~v15 全部超线的根源）
        pool4 = combos if len(combos) <= 1400 else random.Random(step + SEED * 1000).sample(combos, 1400)
        hot4 = tuple(order[:4])
        if hot4 in combos and hot4 not in pool4:
            pool4 = pool4 + [hot4]
        scored = []
        for cc in pool4:
            pk, pp = predict(v, list(cc))
            scored.append((pp, pk, cc))
        scored.sort(key=lambda x: x[0])

        # 出场顺序：代理最优 → 最热4 → 冷窗最优(排名8-26) → 代理第2..6
        picks = [t[2] for t in scored[:12]]
        coolwin = None
        for t in scored:
            c4 = t[2]
            if all(8 <= order.index(i) <= 26 for i in c4):
                coolwin = c4; break
        head = [picks[0]]
        for c in (hot4, coolwin):
            if c and c not in head:
                head.append(c)
        for c in picks[1:]:
            if c not in head:
                head.append(c)
        if not head:
            head = [tuple(pool[:K_FIX])]

        trail = []
        real = []
        NEVAL = M_REAL
        for j, c in enumerate(head):
            if j >= NEVAL:
                break
            open(SETBURN, "w").write(state)
            kk, p, b = run([names[i] for i in c], [int(sgn[i]) for i in c], "s%02d_4_%d" % (step, j))
            real.append((kk, p, b, c, K_FIX))
            # 吃紧：扩算到 EXPAND_N 个
            if j + 1 == M_REAL:
                have = [r[1] for r in real if r[1] is not None]
                if not have or min(have) > EXPAND:
                    NEVAL = min(EXPAND_N, len(head))
        trail.append(("k4", [r[1] for r in real]))
        ladder = "k4" if NEVAL == M_REAL else "k4x%d" % len(real)

        ok = [r for r in real if r[0] is not None]
        f1 = [r for r in ok if (r[1] or 9) <= TRIG]
        f2 = [r for r in ok if (r[1] or 9) <= ACCEPT]
        if f1:
            best = max(f1, key=lambda r: r[0]); flag = ""
        elif f2:
            best = max(f2, key=lambda r: r[0]); flag = " tight"
        else:
            best = min(ok, key=lambda r: (r[1] or 9)); flag = " STILL>"; ladder += "!"
        kk, p, b, c, kused = best
        pk_prev = prev_k
        prev_k = kused
        prev_ppf = p if p is not None else prev_ppf
        for i in c:
            last[i] = step
        print("step%02d k=%d %-9s%s K=%.7f PPF=%.4f | %s | 方向 %s | %s | %.0fs"
              % (step, kused, ladder, flag, kk, p, " ".join(names[i] for i in c),
                 " ".join("%+d" % int(sgn[i]) for i in c),
                 " / ".join("%s:%s" % (g, ",".join("%.4f" % (x or 0) for x in vals)) for g, vals in trail),
                 time.time() - t0))
        out.write("%d,%d,%d,%d,%.7f,%.4f,%.0f,%.0f,%s,\"['%s']\",\"%s\",\"%s\"\n"
                  % (step, step * 2, kused, pk_prev, kk, p, s_topk, float(dis[list(c)].sum()), ladder,
                     "', '".join(names[i] for i in c),
                     " ".join("%+d" % int(sgn[i]) for i in c),
                     ";".join("%.4f" % (r[1] or 0) for r in ok)))
        out.flush()
        if b is not None:
            np.save(os.path.join(CKS, "s%03d.npy" % step), b.astype(np.float32))
            open(META, "a").write("%d,%d,%.4f,%.0f\n" % (step, prev_k, p or 0, time.time() - t0))
        state = rebuild(state, b)
        snaps["s%02d" % step] = b.astype(np.float32) if b is not None else None
finally:
    out.close()
    if snaps:
        np.savez_compressed(os.path.join(ROOT, "states_v17_s%d.npz" % SEED), **snaps)
    open(SETBURN, "w").write(orig)
    print("\nSetBurnup.c2m 已还原；结果 %s" % csvp)
    print("断点目录 %s（每步 s%%03d.npy，可随时 Ctrl-C 后按 START 续跑）" % CKS)
#（注：内容由AI生成）
