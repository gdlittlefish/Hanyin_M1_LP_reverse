# -*- coding: utf-8 -*-
"""从 libapp.so 提取可打印字符串并按关键词定位上下文"""
import re, sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
path = sys.argv[1]
data = open(path, "rb").read()
print("size:", len(data))

# 提取连续可打印 ASCII 串（含中文用 utf-8 保留范围）
runs = re.findall(rb"[\x20-\x7e\xe4-\xe9][\x20-\x7e\x80-\xff]{5,}", data)
print("total runs:", len(runs))

keywords = [
    b"ff00", b"FF00", b"ff02", b"FF02", b"ff03", b"FF03", b"ffe0", b"FFE0",
    b"ff01", b"FF01",
    b"cpcl", b"CPCL", b"tspl", b"TSPL", b"escpos", b"ESC/POS", b"esc pos",
    b"SIZE ", b"GAP ", b"CLS", b"BITMAP", b"PUTBMP", b"DENSITY",
    b"ble", b"Ble", b"BLE",
]

seen = set()
out = []
for r in runs:
    low = r.lower()
    for kw in keywords:
        if kw.lower() in low and r not in seen:
            seen.add(r)
            out.append(r.decode("utf-8", "replace"))
            break

for s in out[:400]:
    print(s[:200])
print("matched:", len(out))
