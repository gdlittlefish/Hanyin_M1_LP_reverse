# -*- coding: utf-8 -*-
"""照片打印：裁剪 → 320x480 → 灰度 → Floyd-Steinberg 抖动 → LZO 光栅 → BLE"""
import sys, time, asyncio, argparse

sys.stdout.reconfigure(encoding="utf-8")

MAC = "06:13:6B:51:F1:5E"
CHR_WRITE = "0000ff02-0000-1000-8000-00805f9b34fb"
CHR_N1 = "0000ff01-0000-1000-8000-00805f9b34fb"
CHR_N3 = "0000ff03-0000-1000-8000-00805f9b34fb"

IMG_W_BYTES = 40
IMG_H_ROWS = 480
STRIP_ROWS = 25

def make_raster(path, crop_x=600, brightness=1.15, rotate=0):
    from PIL import Image, ImageOps
    img = Image.open(path).convert("L")
    if rotate:
        img = img.rotate(-rotate, expand=True)  # 顺时针 rotate 度
    W, H = img.size
    target_ratio = 320 / 480
    if rotate:
        # 旋转后整图适配：等比缩放到填满 320x480（允许少量裁边）
        scale = max(320 / W, 480 / H)
        nw, nh = int(W * scale + 0.5), int(H * scale + 0.5)
        img = img.resize((nw, nh), Image.LANCZOS)
        left = (nw - 320) // 2
        top = (nh - 480) // 2
        img = img.crop((left, top, left + 320, top + 480))
    else:
        target_w = int(H * target_ratio)
        target_w = min(target_w, W)
        crop_x = max(0, min(crop_x, W - target_w))
        img = img.crop((crop_x, 0, crop_x + target_w, H))
        img = img.resize((320, 480), Image.LANCZOS)
    img = ImageOps.autocontrast(img, cutoff=1)
    if brightness != 1.0:
        img = img.point(lambda p: min(255, int(p * brightness)))
    # Floyd-Steinberg 抖动 → 1bpp（PIL: 黑=0，白=非零）
    bw = img.convert("1", dither=Image.Dither.FLOYDSTEINBERG)
    # 打印机约定 bit1=加热(黑) → 整体取反
    return bytes(b ^ 0xFF for b in bw.tobytes())

def build_payload(raster: bytes) -> bytes:
    import lzo
    out = bytearray([0x1B, 0x61, 0x02])
    rows = len(raster) // IMG_W_BYTES
    off = 0
    while off < rows:
        h = min(STRIP_ROWS, rows - off)
        chunk = raster[off * IMG_W_BYTES : (off + h) * IMG_W_BYTES]
        comp = lzo.compress(chunk, 1)[5:]
        assert lzo.decompress(comp, False, len(chunk)) == chunk
        out += bytes([0x1D, 0x76, 0x30, 0x30, IMG_W_BYTES, 0x00, h & 0xFF, 0x00])
        out += len(comp).to_bytes(4, "little")
        out += comp
        off += h
    out += bytes([0x1D, 0x66, 0xC0, 0x03])
    return bytes(out)

async def main(path, crop_x, brightness, rotate):
    from bleak import BleakScanner, BleakClient
    raster = make_raster(path, crop_x, brightness, rotate)
    print(f"raster: {len(raster)} bytes")
    payload = build_payload(raster)
    print(f"payload: {len(payload)} bytes")

    dev = await BleakScanner.find_device_by_address(MAC, timeout=15.0)
    if not dev:
        print("BLE device not found")
        return
    print("FOUND:", dev.name)

    ack_count = 0
    def on_ff03(_h, d):
        nonlocal ack_count
        if bytes(d) == b"\x01\x01":
            ack_count += 1

    async with BleakClient(dev, timeout=15) as client:
        print("CONNECTED mtu =", client.mtu_size)
        await client.start_notify(CHR_N1, lambda h, d: None)
        await client.start_notify(CHR_N3, on_ff03)
        await asyncio.sleep(0.5)

        hs = bytes([0x1B, 0x1C, 0x73, 0x65, 0x74, 0x20, 0x6D, 0x6D, 19, 37])
        await client.write_gatt_char(CHR_WRITE, hs, response=True)
        print("[handshake] set mm 19 37")
        await asyncio.sleep(2.0)

        # 加密（key = 19+37 = 56）
        data = bytes(x ^ 56 for x in payload)
        CH = 180
        t0 = time.time()
        chunks = [data[i:i+CH] for i in range(0, len(data), CH)]
        # 流控：第 idx 个包发出前，打印机应已 ACK 掉 握手(1) + 前 idx 个包
        for idx, chunk in enumerate(chunks):
            expected = 1 + idx
            waited = 0.0
            while ack_count < expected and waited < 3.0:
                await asyncio.sleep(0.01)
                waited += 0.01
            await client.write_gatt_char(CHR_WRITE, chunk, response=True)
            if idx % 20 == 0:
                print(f"  chunk {idx+1}/{len(chunks)} acks={ack_count}")
        print(f"[print] queued {len(data)} bytes in {time.time()-t0:.1f}s, acks={ack_count}")
        # 等剩余 ACK 全部到位
        expected_total = 1 + len(chunks)
        while ack_count < expected_total and time.time() - t0 < 40:
            await asyncio.sleep(0.1)
        print(f"[drain] acks={ack_count}/{expected_total}")
        await asyncio.sleep(4)
        await client.stop_notify(CHR_N1); await client.stop_notify(CHR_N3)
    print("DONE")

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("image")
    p.add_argument("--crop-x", type=int, default=600)
    p.add_argument("--brightness", type=float, default=1.15)
    p.add_argument("--rotate", type=int, default=0, help="顺时针旋转角度（90/180/270）")
    p.add_argument("--preview-only", action="store_true")
    p.add_argument("--ble", action="store_true", help="走蓝牙（默认走 USB，更快更稳）")
    p.add_argument("--usb-printer", default="HPRT M1 USB")
    a = p.parse_args()
    if a.preview_only:
        from PIL import Image
        r = make_raster(a.image, a.crop_x, a.brightness, a.rotate)
        im = Image.frombytes("1", (320, 480), bytes(r))  # bit1=黑 → PIL 1=白，需反着看
        im = im.point(lambda v: 0 if v else 255).convert("L")
        im.resize((480, 720), Image.NEAREST).save("analysis/photo-preview.png")
        print("saved analysis/photo-preview.png")
    elif a.ble:
        asyncio.run(main(a.image, a.crop_x, a.brightness, a.rotate))
    else:
        import os
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from usb_raw import raw_print
        raster = make_raster(a.image, a.crop_x, a.brightness, a.rotate)
        payload = build_payload(raster)
        print(f"raster={len(raster)}B payload={len(payload)}B -> USB")
        ok = raw_print(a.usb_printer, payload, "HPRT photo")
        print("DONE" if ok else "FAILED")
