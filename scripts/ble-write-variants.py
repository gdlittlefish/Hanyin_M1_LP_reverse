# -*- coding: utf-8 -*-
"""BLE 写入变体实验：带响应写 / 20字节分包 / FF01+FF03 双订阅 / 状态查询"""
import sys, asyncio

MAC = "06:13:6B:51:F1:5E"
CHR_WRITE = "0000ff02-0000-1000-8000-00805f9b34fb"
CHR_N1 = "0000ff01-0000-1000-8000-00805f9b34fb"
CHR_N2 = "0000ff03-0000-1000-8000-00805f9b34fb"

def hx(b: bytes) -> str:
    return " ".join(f"{x:02X}" for x in b)

async def main():
    from bleak import BleakScanner, BleakClient

    dev = await BleakScanner.find_device_by_address(MAC, timeout=15.0)
    if not dev:
        print("BLE device not found"); return
    print("FOUND:", dev.name)

    rx1, rx2 = bytearray(), bytearray()
    def on_n1(_h, d): rx1.extend(d); print("  FF01 ->", hx(bytes(d)))
    def on_n2(_h, d): rx2.extend(d); print("  FF03 ->", hx(bytes(d)))

    async with BleakClient(dev, timeout=15) as client:
        print("CONNECTED, mtu =", client.mtu_size)
        await client.start_notify(CHR_N1, on_n1)
        try:
            await client.start_notify(CHR_N2, on_n2)
            n2_ok = True
        except Exception as e:
            n2_ok = False
            print("  FF03 subscribe failed:", e)
        await asyncio.sleep(0.5)

        # 实验 A：状态查询（DLE EOT），带响应写
        print("\n[A] DLE EOT status query, response=True")
        for suffix in (1, 2, 4):
            try:
                await client.write_gatt_char(CHR_WRITE, bytes([0x10, 0x04, suffix]), response=True)
                await asyncio.sleep(0.8)
            except Exception as e:
                print("  write failed:", e)

        # 实验 B：TSPL 20 字节分包 + 间隔，带响应写
        print("\n[B] TSPL 20-byte chunks, response=True")
        tspl = (b'SIZE 40 mm,60 mm\r\nGAP 2 mm,0\r\nDIRECTION 1\r\nCLS\r\n'
                b'TEXT 20,20,"3",0,1,1,"M1 TSPL OK"\r\n'
                b'PRINT 1\r\n')
        try:
            for i in range(0, len(tspl), 20):
                await client.write_gatt_char(CHR_WRITE, tspl[i:i+20], response=True)
                await asyncio.sleep(0.06)
            print("  sent", len(tspl), "bytes in 20-byte chunks")
        except Exception as e:
            print("  chunked write failed:", e)

        await asyncio.sleep(5)

        # 实验 C：写 FF03（若可写）
        if n2_ok:
            print("\n[C] try writing payload to FF03")
            try:
                await client.write_gatt_char(CHR_N2, b'PRINT 1\r\n', response=True)
                await asyncio.sleep(2)
            except Exception as e:
                print("  FF03 not writable:", e)

        await client.stop_notify(CHR_N1)

    print("\nFF01 total:", hx(bytes(rx1)) if rx1 else "none")
    print("FF03 total:", hx(bytes(rx2)) if rx2 else "none")
    print("DONE")

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main())
