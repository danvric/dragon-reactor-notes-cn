#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跑8条.py —— 顺序跑 8 条互不相干的 v17 序列（多起点），每条 180 步。

用法（在 Donjon 根目录）：
    python3 -u 跑8条.py             # 跑 SEED 0~7，约 8~9 小时，适合过夜
    python3 -u 跑8条.py 4           # 只跑前 4 条，约 4~5 小时
    python3 -u 跑8条.py 8 0 1       # SEED 0~1

特点：
  - 已跑完（CSV 满 180 行）的 SEED 自动跳过，中断后再跑不会重头来。
  - 每条单独一份 ai_loop17_s<SEED>.csv / states_v17_s<SEED>.npz / states_v17_s<SEED>/。
  - 不覆盖 ai_loop16_v16.csv 和 states_v16.npz（v16 的结果原封不动）。
"""
import csv
import os
import subprocess
import sys
import time

PY = sys.executable
BASE = [PY, "-u", "ai_loop17.py", "180", "3", "4", "1.400", "1.400", "1", "1.385", "7"]


def done(seed):
    p = "ai_loop17_s%d.csv" % seed
    if not os.path.exists(p):
        return False
    with open(p, encoding="utf-8") as f:
        return sum(1 for _ in csv.reader(f)) - 1 >= 180


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    s0 = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    step = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    if not os.path.exists("rdonjon") or not os.path.exists("ai_loop17.py"):
        sys.exit("请在 Donjon 根目录运行，且 ai_loop17.py 要在这个目录里")

    todo = [s for s in range(s0, s0 + n * step, step) if not done(s)]
    skip = [s for s in range(s0, s0 + n * step, step) if done(s)]
    if skip:
        print("已完成跳过 SEED %s" % skip)
    if not todo:
        print("全部已完成，直接跑 对比8条.py")
        return

    os.makedirs("logs", exist_ok=True)
    t_all = time.time()
    for i, seed in enumerate(todo, 1):
        t0 = time.time()
        print("\n===== SEED %d （第 %d/%d 条）开始 %s ====="
              % (seed, i, len(todo), time.strftime("%H:%M:%S")))
        log = open(os.path.join("logs", "v17_s%d.log" % seed), "w")
        subprocess.run(BASE + [str(seed)], stdout=log, stderr=subprocess.STDOUT)
        log.close()
        dt = time.time() - t0
        used = time.time() - t_all
        print("===== SEED %d 结束，用时 %.0f 分（累计 %.1f 小时，预估还要 %.1f 小时）====="
              % (seed, dt / 60, used / 3600, (dt / max(i, 1)) * (len(todo) - i) / 3600))
    print("\n全部结束，总用时 %.1f 小时。跑 对比8条.py 看结果。" % ((time.time() - t_all) / 3600))


if __name__ == "__main__":
    main()
#（注：内容由AI生成）
