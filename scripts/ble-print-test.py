# -*- coding: utf-8 -*-
"""通过 BLE FF00 服务发送 TSPL 打印测试"""
import sys, asyncio

MAC = "06:13:6B:51:F1:5E"
SVC = "0000ff00-0000-1000-8000-00805f9b34fb"
CHR_WRITE = "0000ff02-0000-1000-8000-00805f9b34fb"
CHR_NOTIFY = "0000ff01-0000-1000-8000-00805f9b34fb"

received = bytearray()

def hx(b: bytes) -> str:
    return " ".join(f"{x:02X}" for x in b)

async def main(lang="tspl"):
    from bleak import BleakScanner, BleakClient

    dev = await BleakScanner.find_device_by_address(MAC, timeout=15.0)
    if not dev:
        print("BLE device not found")
        return
    print("FOUND:", dev.name)

    def on_notify(_handle, data: bytearray):
        received.extend(data)
        print("  NOTIFY ->", hx(bytes(data)))

    async with BleakClient(dev, timeout=15) as client:
        print("CONNECTED, mtu =", client.mtu_size)
        await client.start_notify(CHR_NOTIFY, on_notify)
        await asyncio.sleep(0.5)

        if lang == "tspl":
            payload = (b'SIZE 40 mm,60 mm\r\nGAP 2 mm,0\r\nDIRECTION 1\r\nCLS\r\n'
                       b'TEXT 20,20,"3",0,1,1,"M1 TSPL OK"\r\n'
                       b'BARCODE 20,70,"128",60,1,0,2,2,"12345678"\r\n'
                       b'PRINT 1\r\n')
        elif lang == "cpcl":
            payload = (b'! 0 200 200 480 1\r\n'
                       b'PAGE-WIDTH 320\r\n'
                       b'T 4 0 20 20 M1 CPCL OK\r\n'
                       b'B 128 1 1 20 60 40 12345678\r\n'
                       b'FORM\r\nPRINT\r\n')
        elif lang == "escpos":
            payload = bytes([0x1B, 0x40]) + b"M1 ESCPOS OK\n\n\n"

        # BLE 分包（MTU-3 上限，稳妥 180）
        chunk = 180
        for i in range(0, len(payload), chunk):
            await client.write_gatt_char(CHR_WRITE, payload[i:i+chunk], response=False)
        print(f"[{lang}] sent {len(payload)} bytes")

        await asyncio.sleep(5)
        await client.stop_notify(CHR_NOTIFY)

    if received:
        print("TOTAL NOTIFY:", hx(bytes(received)))
    else:
        print("NO NOTIFY DATA")
    print("DONE")

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "tspl"))
