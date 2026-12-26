# -*- coding: utf-8 -*-
"""BLE GATT 探测：扫描、连接、枚举服务与特征"""
import sys, asyncio

MAC = "06:13:6B:51:F1:5E"

async def main():
    from bleak import BleakScanner, BleakClient
    print("===== BLE scan =====")
    dev = await BleakScanner.find_device_by_address(MAC, timeout=15.0)
    if not dev:
        print("  BLE: device not advertising / not found")
        return
    print("  FOUND:", dev.name, dev.address)
    try:
        async with BleakClient(dev, timeout=15) as client:
            print("  CONNECTED:", client.is_connected, " mtu=", client.mtu_size)
            for s in client.services:
                print(f"  SERVICE {s.uuid}  ({s.description})")
                for c in s.characteristics:
                    print(f"    CHAR {c.uuid}  props={list(c.properties)}")
    except Exception as e:
        print("  CONNECT FAILED:", type(e).__name__, e)

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main())
    print("DONE")
