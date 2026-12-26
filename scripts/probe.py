# -*- coding: utf-8 -*-
"""M1-f15e 链路与指令语言探测：先 SPP(COM4) 后 BLE"""
import sys, time, asyncio

MAC = "06:13:6B:51:F1:5E"
COM = "COM4"

def hx(b: bytes) -> str:
    return " ".join(f"{x:02X}" for x in b)

def spp_probe():
    import serial
    for baud in (9600, 115200):
        print(f"\n===== SPP {COM} @ {baud} =====")
        try:
            sp = serial.Serial(COM, baudrate=baud, timeout=1, write_timeout=5)
        except Exception as e:
            print(f"  OPEN FAILED: {e}")
            continue
        try:
            time.sleep(0.5)
            if sp.in_waiting:
                print("  PENDING:", hx(sp.read(sp.in_waiting)))

            # 1) 状态查询（只读，验证双向链路）：ESC/POS DLE EOT 1/2/4 + ZPL ~HS
            sp.reset_input_buffer()
            sp.write(bytes([0x10, 0x04, 0x01, 0x10, 0x04, 0x02, 0x10, 0x04, 0x04]))
            time.sleep(1.5)
            r = sp.read(sp.in_waiting or 1)
            print("  [status query DLE EOT] ->", (hx(r) if r else "NO RESPONSE"))

            # 2) TSPL 测试标签（用户纸宽 40mm x 60mm）
            tspl = (b'SIZE 40 mm,60 mm\r\nGAP 2 mm,0\r\nDIRECTION 1\r\nCLS\r\n'
                    b'TEXT 20,20,"3",0,1,1,"M1 TSPL OK"\r\n'
                    b'BARCODE 20,70,"128",60,1,0,2,2,"12345678"\r\n'
                    b'PRINT 1\r\n')
            sp.write(tspl)
            print("  [TSPL 40x60 label] sent")
            time.sleep(4)
            r = sp.read(sp.in_waiting or 1)
            print("  [TSPL] ->", (hx(r) if r else "NO RESPONSE"))

            # 3) 裸文本（若为行模式/收据固件会直接打印）
            sp.write(b"M1 PLAIN OK\n\n\n")
            print("  [plain text] sent")
            time.sleep(2)
            r = sp.read(sp.in_waiting or 1)
            print("  [plain] ->", (hx(r) if r else "NO RESPONSE"))
        finally:
            sp.close()

async def ble_probe():
    from bleak import BleakScanner, BleakClient
    print("\n===== BLE scan =====")
    dev = await BleakScanner.find_device_by_address(MAC, timeout=12.0)
    if not dev:
        print("  BLE: device not advertising / not found")
        return
    print("  FOUND:", dev.name, dev.address, "rssi=", getattr(dev, "rssi", None))
    try:
        async with BleakClient(dev, timeout=15) as client:
            print("  CONNECTED:", client.is_connected)
            for s in client.services:
                print(f"  SERVICE {s.uuid}  ({s.description})")
                for c in s.characteristics:
                    print(f"    CHAR {c.uuid}  props={list(c.properties)}")
    except Exception as e:
        print("  CONNECT FAILED:", e)

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    spp_probe()
    asyncio.run(ble_probe())
    print("\nDONE")
