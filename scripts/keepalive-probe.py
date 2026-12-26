# -*- coding: utf-8 -*-
"""保活策略实验：连接后空闲 vs 周期心跳，看 GATT 连接能维持多久
用法:
  python keepalive-probe.py            # 每 15s 发一次状态查询（心跳）
  python keepalive-probe.py --idle     # 什么都不发（对照组）
"""
import sys, time, asyncio, argparse

sys.stdout.reconfigure(encoding="utf-8")

MAC = "06:13:6B:51:F1:5E"
CHR_WRITE = "0000ff02-0000-1000-8000-00805f9b34fb"
CHR_N1 = "0000ff01-0000-1000-8000-00805f9b34fb"
CHR_N3 = "0000ff03-0000-1000-8000-00805f9b34fb"

# 查询类指令（与 App 打印前发出的一致，不出纸）
HEARTBEAT_CMDS = [
    bytes([0x1B, 0x12, 0x64]),                      # ESC DC1 'd'  状态查询
    bytes([0x1B, 0x12, 0x73]),                      # ESC DC1 's'  状态查询
]

async def main(idle=False, duration=180, interval=15):
    from bleak import BleakScanner, BleakClient
    dev = await BleakScanner.find_device_by_address(MAC, timeout=15.0)
    if not dev:
        print("RESULT: device not found (printer asleep / powered off)")
        return
    print(f"FOUND: {dev.name}")

    rx = {"ff01": bytearray(), "ff03": bytearray(), "ff03_acks": 0}
    def on_n1(_h, d): rx["ff01"].extend(d)
    def on_n3(_h, d):
        rx["ff03"].extend(d)
        if bytes(d) == b"\x01\x01":
            rx["ff03_acks"] += 1

    t0 = time.time()
    try:
        async with BleakClient(dev, timeout=15) as client:
            print(f"CONNECTED mtu={client.mtu_size}")
            # FF01/FF03 订阅可能偶发失败（服务发现抖动），非致命
            try:
                await client.start_notify(CHR_N1, on_n1)
            except Exception as e:
                print(f"  (FF01 subscribe skipped: {type(e).__name__})")
            try:
                await client.start_notify(CHR_N3, on_n3)
            except Exception as e:
                print(f"  (FF03 subscribe skipped: {type(e).__name__})")
            await asyncio.sleep(0.3)

            mode = "IDLE(no heartbeat)" if idle else f"HEARTBEAT every {interval}s"
            print(f"MODE: {mode}, duration {duration}s")

            next_hb = time.time() + interval
            last_report = time.time()
            cmd_idx = 0
            while time.time() - t0 < duration:
                await asyncio.sleep(1)
                elapsed = time.time() - t0

                if not client.is_connected:
                    print(f"[{elapsed:6.1f}s] *** GATT DISCONNECTED ***")
                    break

                if not idle and time.time() >= next_hb:
                    cmd = HEARTBEAT_CMDS[cmd_idx % len(HEARTBEAT_CMDS)]
                    cmd_idx += 1
                    try:
                        await client.write_gatt_char(CHR_WRITE, cmd, response=True)
                        print(f"[{elapsed:6.1f}s] heartbeat #{cmd_idx} sent ({cmd.hex(' ')}), "
                              f"acks={rx['ff03_acks']}, rx_ff01={bytes(rx['ff01'])[-8:].hex(' ')}")
                    except Exception as e:
                        print(f"[{elapsed:6.1f}s] heartbeat FAILED: {type(e).__name__}: {e}")
                    next_hb = time.time() + interval

                if time.time() - last_report >= 60:
                    print(f"[{elapsed:6.1f}s] alive, acks={rx['ff03_acks']}")
                    last_report = time.time()

            elapsed = time.time() - t0
            alive = client.is_connected
            print(f"\n=== RESULT after {elapsed:.0f}s: connected={alive}, heartbeats={cmd_idx}, acks={rx['ff03_acks']} ===")
            print(f"    ff03 total: {bytes(rx['ff03'])[:40].hex(' ')}")
    except Exception as e:
        print(f"CONNECTION ERROR after {time.time()-t0:.0f}s: {type(e).__name__}: {e}")

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--idle", action="store_true")
    p.add_argument("--duration", type=int, default=180)
    p.add_argument("--interval", type=int, default=15)
    a = p.parse_args()
    asyncio.run(main(a.idle, a.duration, a.interval))
