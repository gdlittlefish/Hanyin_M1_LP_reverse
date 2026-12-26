# -*- coding: utf-8 -*-
"""位极性裁定实验：一张标签三条带
条带1: 全 0xFF   条带2: 全 0x00   条带3: 0xAA 竖条纹
用户报告哪段黑哪段白 → 确定打印机位约定
"""
import sys, time, asyncio
sys.stdout.reconfigure(encoding="utf-8")

MAC = "06:13:6B:51:F1:5E"
CHR_WRITE = "0000ff02-0000-1000-8000-00805f9b34fb"

async def main():
    import bleak, lzo
    dev = await bleak.BleakScanner.find_device_by_address(MAC, timeout=15.0)
    if not dev:
        print("device not found"); return
    print("FOUND:", dev.name)
    async with bleak.BleakClient(dev, timeout=15) as client:
        frame = bytearray()
        patterns = [
            ("ALL-FF",  b"\xff" * (40 * 25)),
            ("ALL-00",  b"\x00" * (40 * 25)),
            ("AA-stripes", bytes([0xAA]) * (40 * 25)),
        ]
        for name, chunk in patterns:
            comp = lzo.compress(chunk, 1)[5:]
            assert lzo.decompress(comp, False, len(chunk)) == chunk
            frame += bytes([0x1D, 0x76, 0x30, 0x30, 40, 0, 25, 0])
            frame += len(comp).to_bytes(4, "little")
            frame += comp
            print(f"strip {name}: comp={len(comp)}B")
        frame += bytes([0x1D, 0x66, 0xC0, 0x03])
        for i in range(0, len(frame), 180):
            await client.write_gatt_char(CHR_WRITE, frame[i:i+180], response=False)
            await asyncio.sleep(0.012)
        print(f"sent {len(frame)} bytes")
        await asyncio.sleep(4)
    print("DONE")

if __name__ == "__main__":
    asyncio.run(main())
