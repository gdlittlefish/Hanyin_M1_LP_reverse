# -*- coding: utf-8 -*-
"""解析 Android btsnoop_hci.log：提取 ATT 层的 GATT 写入与通知
输出按时间排序的 ATT 事务（写入/通知），便于还原打印协议。
"""
import sys, struct

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

def hx(b): return " ".join(f"{x:02X}" for x in b)

ATT_NAMES = {
    0x08: "ReadByTypeReq", 0x09: "ReadByTypeRsp",
    0x10: "ReadByGroupReq", 0x11: "ReadByGroupRsp",
    0x12: "WriteReq", 0x13: "WriteRsp",
    0x1B: "HandleNotify", 0x1D: "HandleIndicate",
    0x52: "WriteCmd", 0x2A: "ExecWrite", 0x04: "ReadReq", 0x0B: "ReadRsp",
}

def parse(path):
    data = open(path, "rb").read()
    if data[:8] != b"btsnoop\0":
        print("not a btsnoop file:", data[:16]); return
    version, datalink = struct.unpack(">II", data[8:16])
    print(f"btsnoop version={version} datalink={datalink} (1002=H4,1005=monitor)")

    records = []
    off = 16
    idx = 0
    while off + 24 <= len(data):
        orig_len, incl_len, flags, drops, ts = struct.unpack(">IIIIQ", data[off:off+24])
        off += 24
        pkt = data[off:off+incl_len]
        off += incl_len
        idx += 1
        if not pkt:
            continue
        direction = "RX" if (flags & 1) else "TX"  # bit0: 0=host->ctrl(TX), 1=ctrl->host(RX)
        ptype = pkt[0]
        if ptype != 0x02:  # 只看 ACL
            continue
        # ACL: handle+flags(2, LE), datalen(2, LE)
        hf, dlen = struct.unpack("<HH", pkt[1:5])
        acl_handle = hf & 0x0FFF
        l2 = pkt[5:5+dlen]
        if len(l2) < 4:
            continue
        l2len, cid = struct.unpack("<HH", l2[:4])
        payload = l2[4:4+l2len]
        if cid != 0x0004:  # ATT only
            continue
        if not payload:
            continue
        op = payload[0]
        name = ATT_NAMES.get(op, f"ATT_{op:02X}")
        if op in (0x52, 0x12):       # write cmd/req: handle(2 LE) + value
            h = struct.unpack("<H", payload[1:3])[0]
            records.append((idx, direction, "WRITE", h, payload[3:], ts))
        elif op in (0x1B, 0x1D):     # notify/indicate: handle(2 LE) + value
            h = struct.unpack("<H", payload[1:3])[0]
            records.append((idx, direction, "NOTIFY", h, payload[3:], ts))
        else:
            records.append((idx, direction, name, None, payload[1:], ts))

    print(f"ATT records: {len(records)}")
    # 统计句柄流量
    from collections import defaultdict
    vol = defaultdict(int)
    for _, _, kind, h, v, _ in records:
        if h is not None:
            vol[(h, kind)] += len(v)
    print("\n=== handle volume ===")
    for (h, kind), n in sorted(vol.items()):
        print(f"  handle 0x{h:04X} {kind}: {n} bytes")

    print("\n=== ATT stream ===")
    for idx, direction, kind, h, v, ts in records:
        tag = f"[{idx:5d} {direction} {kind:13s} h=0x{h:04X}]" if h is not None else f"[{idx:5d} {direction} {kind:13s}        ]"
        text = ""
        try:
            text = v.decode("ascii")
            text = "".join(c if 32 <= ord(c) < 127 else "" for c in text)
        except Exception:
            pass
        if len(v) > 64:
            print(tag, hx(v[:64]), "...", f"({len(v)}B)", repr(text[:40]))
        else:
            print(tag, hx(v), repr(text) if text else "")

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parse(sys.argv[1])
