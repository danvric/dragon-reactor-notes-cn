#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tidy.py —— 只把日志和每次生成的 deck 归到 logs/，不删任何东西；然后尝试提交并推送。"""
import os, glob, shutil, subprocess

ROOT = os.getcwd()
os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)

moved = 0
for pat in ("*.log", "cd_*.log", "scan_*.log", "base_step*.log", "loop5_*.log",
            "dump_run_*.log", "replay_*.log", "bug_n*.log", "verify_*.log",
            "temp_run.log", "Candu6.x2m", "dump_deck*.x2m"):
    for p in glob.glob(os.path.join(ROOT, pat)):
        dst = os.path.join(ROOT, "logs", os.path.basename(p))
        shutil.move(p, dst)
        moved += 1
print("已归档 %d 个日志/deck 到 logs/" % moved)

open(os.path.join(ROOT, ".gitignore"), "w").write("""logs/
*.log
Linux_x86_64/
temp_run.log
Candu6.x2m
data/Candu6.x2m
__pycache__/
""")
print("已写入 .gitignore")

print("\n根目录现在的文件：")
for f in sorted(os.listdir(ROOT)):
    p = os.path.join(ROOT, f)
    sz = os.path.getsize(p) / 1024.0 if os.path.isfile(p) else 0
    print("  %-40s %8.1f KB" % (f, sz) if os.path.isfile(p) else "  %s/" % f)

print("\n=== git ===")
r = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True)
if r.returncode != 0:
    print("这个目录不是 git 仓库。要保存到 GitHub，请告诉我仓库克隆在哪，或者把 Donjon 复制到仓库里的 DONJON/ 目录再提交。")
else:
    print(subprocess.run(["git", "status", "--short"], capture_output=True, text=True).stdout[:2000])
    for cmd in (["git", "add", "-A"],
                ["git", "commit", "-m", "honest state transfer: constant 7s/step, honest baseline, data collection"],
                ["git", "push"]):
        r = subprocess.run(cmd, capture_output=True, text=True)
        print("$", " ".join(cmd), "->", r.returncode)
        if r.stdout: print(r.stdout[-800:])
        if r.stderr: print(r.stderr[-800:])
