# -*- coding: utf-8 -*-
"""诊断：干净连接 + 服务表检查 + 心跳保活观察
用法: python link-diag.py [--minutes 5] [--hb 20]
"""
import sys, time, asyncio, argparse

sys.stdout.reconfigure(encoding="utf-8")

MAC = "06:13:6B:51:F1:5E"
SVC = "0000ff00-0000-1000-8000-00805f9b34fb"
W = "0000ff02-0000-1000-8000-00805f9b34fb"
N1 = "0000ff01-0000-1000-8000-00805f9b34fb"
N3 = "0000ff03-0000-1000-8000-00805f9b34fb"


async def open_link(tag="", wait_s=60):
    from bleak import BleakScanner, BleakClient
    print(f"{tag}waiting for advertisement (up to {wait_s}s)...")
    dev = None
    deadline = time.time() + wait_s
    while time.time() < deadline and dev is None:
        dev = await BleakScanner.find_device_by_address(MAC, timeout=10.0)
        if dev is None:
            print(f"{tag}  not seen, keep scanning...")
        await asyncio.sleep(1)
    if not dev:
        print(f"{tag}NOT ADVERTISING in {wait_s}s")
        return None, None
    print(f"{tag}found {dev.name}, connecting...")
    client = BleakClient(dev, timeout=20)
    await client.connect()
    for wait in (0.3, 0.5, 1.0, 1.5):
        await asyncio.sleep(wait)
        svcs = list(client.services)
        found = [s for s in svcs if str(s.uuid).lower() == SVC]
        if found and any(str(c.uuid).lower() == W for c in found[0].characteristics):
            print(f"{tag}services OK after +{wait}s: {len(svcs)} svc, "
                  f"FF00 chars={[str(c.uuid)[4:8] for c in found[0].characteristics]}")
            return client, svcs
        print(f"{tag}  +{wait}s: incomplete ({len(svcs)} svc)")
    print(f"{tag}services NEVER complete -> disconnect")
    await client.disconnect()
    return None, None


async def main(minutes, hb_interval):
    acks = {"n": 0}
    f01 = bytearray()

    client, _ = await open_link("[diag] ")
    if not client:
        print("RESULT: cannot establish clean link")
        return

    def on_n1(_h, d):
        f01.extend(d)

    def on_n3(_h, d):
        if bytes(d) == b"\x01\x01":
            acks["n"] += 1

    try:
        await client.start_notify(N1, on_n1)
    except Exception as e:
        print("  FF01 sub skip:", type(e).__name__)
    try:
        await client.start_notify(N3, on_n3)
    except Exception as e:
        print("  FF03 sub skip:", type(e).__name__)

    t0 = time.time()
    end = t0 + minutes * 60
    next_hb = t0 + hb_interval
    hb_n = 0
    print(f"== keeping link for {minutes} min, heartbeat every {hb_interval}s ==")

    while time.time() < end:
        await asyncio.sleep(1)
        el = time.time() - t0
        if not client.is_connected:
            print(f"[{el:6.0f}s] *** DISCONNECTED by printer ***")
            break
        if time.time() >= next_hb:
            hb_n += 1
            try:
                await client.write_gatt_char(W, bytes([0x1B, 0x12, 0x64]), response=True)
                print(f"[{el:6.0f}s] hb#{hb_n} ok  acks={acks['n']}  ff01={bytes(f01[-6:]).hex(' ')}")
            except Exception as e:
                print(f"[{el:6.0f}s] hb#{hb_n} FAIL {type(e).__name__}: {e}")
            next_hb = time.time() + hb_interval

    el = time.time() - t0
    print(f"\nRESULT: survived {el:.0f}s, heartbeats={hb_n}, connected={client.is_connected}, acks={acks['n']}")
    try:
        await client.disconnect()
    except Exception:
        pass


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--minutes", type=float, default=5)
    p.add_argument("--hb", type=int, default=20)
    a = p.parse_args()
    asyncio.run(main(a.minutes, a.hb))
