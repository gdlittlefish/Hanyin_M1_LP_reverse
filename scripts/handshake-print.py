# -*- coding: utf-8 -*-
"""HPRT 握手 + XOR 加密打印实验
协议（来自 HPRTAndroidSDK.Check.ChackHands / BTOperator）：
1. 明文发送 1B 1C 73 65 74 20 6D 6D <n> <m>   (ESC GS "set mm" n m, n,m in 1..100)
2. 期待响应 "OK"(4F 4B) 或 "NG"(4E 47)
3. 之后所有打印数据逐字节 XOR (n+m)
"""
import sys, asyncio

MAC = "06:13:6B:51:F1:5E"
CHR_WRITE = "0000ff02-0000-1000-8000-00805f9b34fb"
CHR_N1 = "0000ff01-0000-1000-8000-00805f9b34fb"
CHR_N3 = "0000ff03-0000-1000-8000-00805f9b34fb"

def hx(b: bytes) -> str:
    return " ".join(f"{x:02X}" for x in b)

def xor(data: bytes, key: int) -> bytes:
    return bytes(x ^ key for x in data)

async def main():
    from bleak import BleakScanner, BleakClient

    dev = await BleakScanner.find_device_by_address(MAC, timeout=15.0)
    if not dev:
        print("BLE device not found"); return
    print("FOUND:", dev.name)

    log = []
    def mk(tag):
        def cb(_h, d):
            log.append((tag, bytes(d)))
            print(f"  {tag} -> {hx(bytes(d))}  ({bytes(d)!r})")
        return cb

    n, m = 18, 52
    key = (n + m) & 0xFF
    print(f"handshake key = n+m = {n}+{m} = {key} (0x{key:02X})")

    async with BleakClient(dev, timeout=15) as client:
        print("CONNECTED, mtu =", client.mtu_size)
        await client.start_notify(CHR_N1, mk("FF01"))
        await client.start_notify(CHR_N3, mk("FF03"))
        await asyncio.sleep(0.5)

        # 1) 握手（明文）
        hs = bytes([0x1B, 0x1C, 0x73, 0x65, 0x74, 0x20, 0x6D, 0x6D, n, m])
        await client.write_gatt_char(CHR_WRITE, hs, response=True)
        print("[handshake] sent:", hx(hs))
        await asyncio.sleep(2.5)

        ok = any(b"\x4f\x4b" in d for _, d in log)
        ng = any(b"\x4e\x47" in d for _, d in log)
        print(f"[handshake result] OK={ok} NG={ng} total_notify={len(log)}")

        if not ok:
            print("NO 'OK' — 打印机可能不在这个模式，停止。")
            await client.stop_notify(CHR_N1); await client.stop_notify(CHR_N3)
            return

        # 2) 加密 TSPL 打印（key = n+m）
        tspl = (b'SIZE 40 mm,60 mm\r\nGAP 2 mm,0\r\nDIRECTION 1\r\nCLS\r\n'
                b'TEXT 20,20,"3",0,1,1,"M1 TSPL OK"\r\n'
                b'TEXT 20,70,"3",0,1,1,"KEY 70"\r\n'
                b'PRINT 1\r\n')
        payload = xor(tspl, key)
        chunk = 180
        for i in range(0, len(payload), chunk):
            await client.write_gatt_char(CHR_WRITE, payload[i:i+chunk], response=True)
            await asyncio.sleep(0.05)
        print(f"[TSPL encrypted] sent {len(payload)} bytes (key 0x{key:02X})")
        await asyncio.sleep(5)
        await client.stop_notify(CHR_N1); await client.stop_notify(CHR_N3)

    print("DONE — 请看打印机是否出纸")

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main())
