# -*- coding: utf-8 -*-
"""系统提取 libapp.so 中协议相关字符串，输出到文件供阅读"""
import re, sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

src = sys.argv[1]
out = sys.argv[2]
data = open(src, "rb").read()

# 可打印 ASCII 串（>=4），Dart 字符串池是紧凑排布的
runs = re.findall(rb"[\x20-\x7e]{4,}", data)
print("runs:", len(runs))

pats = [
    r"HPRT", r"Hprt", r"hprt",
    r"[Pp]rotocol",
    r"CPCL", r"TSPL", r"ESC", r"PPLA", r"PPLB", r"ZPL", r"DPP",
    r"[Hh]andshake",
    r"[Bb]le", r"BLE", r"[Bb]luetooth",
    r"ff02", r"FF02", r"ff00", r"FF00", r"ff03", r"FF03", r"ff01", r"FF01",
    r"[Dd]ensity", r"[Dd]IRECTION", r"[Ss]IZE ", r"\bGAP\b", r"\bCLS\b",
    r"BITMAP", r"PUTBMP", r"PCX", r"[Bb]itmap",
    r"[Ss]end.*[Dd]ata", r"[Ww]rite.*[Cc]har",
    r"[Pp]acket", r"[Cc]hunk", r"MTU", r"mtu",
    r"[Aa]ck", r"ACK",
    r"[Pp]rint.*[Rr]equest", r"PrintRequest", r"PrintTask", r"PrintJob",
    r"0x55", r"\\x55", r"U\b.*55",
    r"[Ss]tate", r"STATUS", r"[Ss]tatus",
    r"[Ss]plit", r"[Ss]egment",
    r"notify", r"Notify", r"NOTIFY",
    r"[Ww]ake", r"[Wu]p\b",
    r"[Cc]onnect", r"[Dd]isconnect",
    r"[Rr]eceive", r"[Rr]ead.*[Cc]har",
    r"[Tt]ransport", r"[Cc]hannel",
]
big = re.compile("|".join(pats))

uniq = []
seen = set()
for r in runs:
    s = r.decode("ascii", "replace")
    if s in seen:
        continue
    seen.add(s)
    if big.search(s):
        uniq.append(s)

with open(out, "w", encoding="utf-8") as f:
    for s in uniq:
        f.write(s + "\n")
print("matched:", len(uniq), "->", out)
