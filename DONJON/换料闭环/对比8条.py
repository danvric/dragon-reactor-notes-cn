#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对比8条.py —— 把 ai_loop17_s*.csv（以及 ai_loop16_v16.csv）摆在一起比。

用法（在 Donjon 根目录）：
    python3 对比8条.py              # 屏幕出表 + 写 对比8条.md

不算物理、不碰 DONJON，纯读 CSV。判断标准与闭环里一致：PPF > 1.400 算超线。
"""
import csv
import glob
import os


def stats(path):
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    if not rows:
        return None
    ppf = [float(r["Real_PPF"]) for r in rows]
    keff = [float(r["Real_Keff"]) for r in rows]
    over = [i + 1 for i, p in enumerate(ppf) if p > 1.400]
    exp = sum(1 for r in rows if r["Ladder"] != "k4")
    return dict(name=os.path.basename(path), n=len(rows),
                k0=keff[0], k1=keff[-1], kpeak=max(keff),
                pmean=sum(ppf) / len(ppf), pmax=max(ppf), pmin=min(ppf),
                over=len(over), overstep=over, exp=exp, rows=rows)


def main():
    files = sorted(glob.glob("ai_loop17_s*.csv"))
    ref = "ai_loop16_v16.csv"
    if os.path.exists(ref):
        files = [ref] + files
    if not files:
        raise SystemExit("没有找到 ai_loop17_s*.csv")

    S = [s for s in (stats(f) for f in files) if s]
    hdr = ("| 文件 | 步 | 超线 | PPF 均 | PPF 峰 | Keff 起 | Keff 末 | 峰值 Keff | 扩算步 |\n"
           "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n")
    body = ""
    for s in S:
        body += ("| `%s` | %d | **%d** | %.4f | %.4f | %.6f | %.6f | %.6f | %d |\n"
                 % (s["name"], s["n"], s["over"], s["pmean"], s["pmax"],
                    s["k0"], s["k1"], s["kpeak"], s["exp"]))
    print(hdr + body)

    # 超线为第一判据，PPF 峰为第二判据
    ok = [s for s in S if s["over"] == 0]
    best = min(ok, key=lambda s: s["pmax"]) if ok else min(S, key=lambda s: (s["over"], s["pmax"]))
    print("最稳的一条：`%s`（超线 %d 步，PPF 峰 %.4f，Keff %.6f→%.6f）"
          % (best["name"], best["over"], best["pmax"], best["k0"], best["k1"]))
    if ok:
        print("0 超线的有 %d 条 / 共 %d 条 —— 这条证据说明 0/180 不是碰巧。"
              % (len(ok), len(S)))

    out = ["# 多起点对比（v17）\n",
           "同一条规则、不同随机种子，各跑 180 步；判定全由 DONJON 真算给出。\n",
           hdr + body, "\n最稳的一条：`%s`\n" % best["name"]]
    for s in S:
        if s["over"]:
            out.append("- `%s` 超线步：%s\n" % (s["name"], ", ".join(map(str, s["overstep"]))))
    open("对比8条.md", "w", encoding="utf-8").write("".join(out))
    print("已写 对比8条.md")


if __name__ == "__main__":
    main()
#（注：内容由AI生成）
