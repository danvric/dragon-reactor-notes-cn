#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读检查 DONJON Candu6.result 中的 Keff 与 CHANNEL-POWER PPF。

不会运行 DONJON，不修改输入/输出文件。
用法：
    python3 audit_donjon_result.py /path/to/Linux_x86_64/Candu6.result
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

NUM = r"([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?)"
MAXAVG_RE = re.compile(r"MAX\s*/\s*AVG\s*=\s*" + NUM, re.I)
KEFF_RE = re.compile(r"K\s*-\s*EFFECTIVE\s*:\s*" + NUM, re.I)
CHANNEL_RE = re.compile(r"CHANNEL\s*-\s*POWER\s+FORM\s+FACTOR", re.I)


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    path = Path(sys.argv[1]).expanduser()
    if not path.is_file():
        print(f"文件不存在: {path}")
        return 2
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()

    print(f"文件: {path}")
    print("MAX/AVG 项目（按出现顺序）：")
    all_maxavg = []
    for i, line in enumerate(lines):
        for match in MAXAVG_RE.finditer(line):
            all_maxavg.append((i + 1, float(match.group(1)), line.strip()))
            print(f"  line {i+1}: {float(match.group(1)):.6f} | {line.strip()}")

    channel_values = []
    for i, line in enumerate(lines):
        if CHANNEL_RE.search(line):
            # 当前 DONJON 输出通常在同一行；同时容忍下一行续写。
            window = " ".join(lines[i:min(i + 3, len(lines))])
            match = MAXAVG_RE.search(window)
            if match:
                channel_values.append((i + 1, float(match.group(1))))
            else:
                channel_values.append((i + 1, None))

    print("\nCHANNEL-POWER FORM FACTOR 专属解析：")
    for line_no, value in channel_values:
        print(f"  line {line_no}: " + (f"PPF={value:.6f}" if value is not None else "未找到 MAX/AVG"))

    keff_values = []
    for i, line in enumerate(lines):
        for match in KEFF_RE.finditer(line):
            keff_values.append((i + 1, float(match.group(1))))
    print("\nKeff 解析：")
    for line_no, value in keff_values[-10:]:
        print(f"  line {line_no}: Keff={value:.8f}")

    errors = []
    valid_channel = [x for x in channel_values if x[1] is not None]
    if not valid_channel:
        errors.append("没有解析到 CHANNEL-POWER FORM FACTOR 的 MAX/AVG")
    elif len(valid_channel) > 1:
        print("\n注意：文件中出现多个 CHANNEL-POWER FORM FACTOR 段；最后一个值视为最后一次计算。")
    if not keff_values:
        errors.append("没有解析到 K-EFFECTIVE 数值")
    if all_maxavg and valid_channel:
        last_any = all_maxavg[-1][1]
        last_channel = valid_channel[-1][1]
        print(f"\n最后一个 MAX/AVG={last_any:.6f}; 最后一个 channel PPF={last_channel:.6f}; "
              f"两者相同={abs(last_any-last_channel) < 1e-9}")
    if errors:
        for error in errors:
            print("FAIL:", error)
        return 1
    print("\n检查完成。注意：本脚本只做文本解析，不验证物理模型或模拟正确性。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
