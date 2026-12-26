# -*- coding: utf-8 -*-
"""握手 + 加密 CPCL 打印实验"""
import sys, asyncio

MAC = "06:13:6B:51:F1:5E"
CHR_WRITE = "0000ff02-0000-1000-8000-00805f9b34fb"
CHR_N1 = "0000ff01-0000-1000-8000-00805f9b34fb"
CHR_N3 = "0000ff03-0000-1000-8000-00805f9b34fb"

def hx(b): return " ".join(f"{x:02X}" for x in b)
def xor(d, k): return bytes(x ^ k for x in d)

async def main(lang="cpcl"):
    from bleak import BleakScanner, BleakClient
    dev = await BleakScanner.find_device_by_address(MAC, timeout=15.0)
    if not dev:
        print("BLE device not found"); return
    print("FOUND:", dev.name)
    def mk(tag):
        def cb(_h, d):
            print(f"  {tag} -> {hx(bytes(d))} ({bytes(d)!r})")
        return cb

    n, m = 33, 61
    key = (n + m) & 0xFF
    print(f"key = {n}+{m} = {key} (0x{key:02X})")

    async with BleakClient(dev, timeout=15) as client:
        print("CONNECTED mtu =", client.mtu_size)
        await client.start_notify(CHR_N1, mk("FF01"))
        await client.start_notify(CHR_N3, mk("FF03"))
        await asyncio.sleep(0.5)
        hs = bytes([0x1B, 0x1C, 0x73, 0x65, 0x74, 0x20, 0x6D, 0x6D, n, m])
        await client.write_gatt_char(CHR_WRITE, hs, response=True)
        print("[handshake] sent")
        await asyncio.sleep(2.5)
        # 检查 OK
        if lang == "cpcl":
            payload = (b'! 0 200 200 480 1\r\n'
                       b'PAGE-WIDTH 320\r\n'
                       b'T 4 0 20 20 M1 CPCL OK\r\n'
                       b'B 128 1 1 20 60 40 12345678\r\n'
                       b'FORM\r\nPRINT\r\n')
        elif lang == "init":
            # ESC @ 初始化 + TSPL
            payload = b'\x1b\x40' + (b'SIZE 40 mm,60 mm\r\nDIRECTION 1\r\nCLS\r\n'
                      b'TEXT 20,20,"3",0,1,1,"M1 INIT OK"\r\nPRINT 1\r\n')
        enc = xor(payload, key)
        for i in range(0, len(enc), 180):
            await client.write_gatt_char(CHR_WRITE, enc[i:i+180], response=True)
            await asyncio.sleep(0.05)
        print(f"[{lang} encrypted] sent {len(enc)} bytes")
        await asyncio.sleep(5)
        await client.stop_notify(CHR_N1); await client.stop_notify(CHR_N3)
    print("DONE")

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "cpcl"))
