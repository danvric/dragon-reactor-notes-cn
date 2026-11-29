#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
交接核对.py —— 只检查一个 CSV 自洽不自洽，不重算。

用法：
    python3 交接核对.py                       # 默认查 ./ai_loop16_v16.csv
    python3 交接核对.py 我的.csv               # 查指定文件
    python3 交接核对.py 我的.csv 仓库的.csv     # 再加一个：跟参考结果比全局量

检查的都是"不需要 DONJON 就能判"的硬条件。全部 OK 才说明这份 CSV
是可解释的，能拿去和别的方案比。
"""
import csv
import os
import sys

CAP = 1.40


def load(p):
    return list(csv.DictReader(open(p, encoding="utf-8-sig")))


def check(p):
    R = load(p)
    bad = []

    # 1. 步号连续
    steps = [int(r["Step"]) for r in R]
    if steps != list(range(steps[0], steps[0] + len(R))):
        bad.append("步号不连续：%s" % steps[:10])

    # 2. Day = 2*Step
    off = [r["Step"] for r in R if int(r["Day"]) != 2 * int(r["Step"])]
    if off:
        bad.append("Day≠2×Step 的行：%s" % off[:10])

    # 3. 通道个数 = k
    cnt = []
    for r in R:
        names = [x for x in r["Channels"].replace("'", "").replace('"', "")
                 .strip("[]").split(",") if x.strip()]
        if len(names) != int(r["k"]):
            cnt.append(r["Step"])
    if cnt:
        bad.append("通道数≠k 的行：%s" % cnt[:10])

    # 4. 选中的 PPF 必须出现在 Cands 里
    miss = []
    for r in R:
        cs = [float(x) for x in r["Cands"].replace(";", " ").split() if x]
        if not any(abs(float(r["Real_PPF"]) - v) < 1e-4 for v in cs):
            miss.append(r["Step"])
    if miss:
        bad.append("选中 PPF 不在候选里的行：%s" % miss[:10])

    # 5. 空值
    empty = [r["Step"] for r in R
             if not r.get("Real_Keff") or not r.get("Real_PPF")]
    if empty:
        bad.append("有空值的行：%s" % empty[:10])

    # 6. 违规数（这是业务判据，不算错，只报告）
    viol = [r["Step"] for r in R if float(r["Real_PPF"]) > CAP]

    keff = [float(r["Real_Keff"]) for r in R]
    ppf = [float(r["Real_PPF"]) for r in R]

    print("文件：%s" % p)
    print("  行数            %d" % len(R))
    print("  PPF   均值/峰/谷  %.4f / %.4f / %.4f" % (sum(ppf) / len(ppf), max(ppf), min(ppf)))
    print("  Keff  起/末/峰    %.7f / %.7f / %.7f" % (keff[0], keff[-1], max(keff)))
    print("  超 %.2f 的步数    %d" % (CAP, len(viol)))
    if viol:
        print("  违规步          %s" % viol[:20])

    print("  自洽检查：", "全部通过" if not bad else "")
    for b in bad:
        print("    [FAIL] %s" % b)
    return dict(n=len(R), ppf_avg=sum(ppf) / len(ppf), ppf_max=max(ppf),
                ppf_min=min(ppf), k0=keff[0], keff_end=keff[-1],
                keff_max=max(keff), viol=len(viol), bad=bad)


def main():
    a = sys.argv[1:]
    p = a[0] if a else "./ai_loop16_v16.csv"
    if not os.path.exists(p):
        print("找不到 %s；请把路径传进来" % p)
        sys.exit(1)
    mine = check(p)

    if len(a) > 1:
        print("\n---- 与参考对比：%s ----" % a[1])
        ref = check(a[1])
        print("\n  %-16s %12s %12s" % ("指标", "你的", "参考"))
        for k, fmt in [("n", "%d"), ("ppf_avg", "%.4f"), ("ppf_max", "%.4f"),
                       ("ppf_min", "%.4f"), ("k0", "%.7f"),
                       ("keff_end", "%.7f"), ("keff_max", "%.7f"), ("viol", "%d")]:
            print("  %-16s " % k + (fmt % mine[k]).rjust(12) + (fmt % ref[k]).rjust(13))
        print("\n  判定：超线数应为 0；PPF 均值落 1.35~1.37；Keff 末落 1.003~1.004。")
        print("  逐位一致不是必须的（抽样无固定种子），形态一致即可。")


if __name__ == "__main__":
    main()
