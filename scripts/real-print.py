# -*- coding: utf-8 -*-
"""阶段1：完全复刻汉码 App 的真实打印流程
协议（logcat 实录逆向）：
  握手: 1B 1C "set mm" <n> <m>  → FF01 回 "OK"，密钥 = (n+m) & 0xFF
  之后所有字节 XOR 密钥
  打印: 1B 61 02 + N×[1D 76 30 30 xL xH yL yH clen(LE32) LZO数据] + 1D 66 C0 03
  光栅: 320 dots 宽(40字节/行) 203dpi，每条带 25 行，LZO1X-1 压缩
"""
import sys, time, asyncio

sys.stdout.reconfigure(encoding="utf-8")

MAC = "06:13:6B:51:F1:5E"
CHR_WRITE = "0000ff02-0000-1000-8000-00805f9b34fb"
CHR_N1 = "0000ff01-0000-1000-8000-00805f9b34fb"
CHR_N3 = "0000ff03-0000-1000-8000-00805f9b34fb"

IMG_W_BYTES = 40   # 320 dots
IMG_H_ROWS = 480   # 60mm @ 203dpi
STRIP_ROWS = 25

def hx(b): return " ".join(f"{x:02X}" for x in b)

def make_label(variant: int) -> bytes:
    """生成 320x480 1bpp 位图（1=黑），返回 packed raster bytes"""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("1", (IMG_W_BYTES * 8, IMG_H_ROWS), 1)  # 白底
    d = ImageDraw.Draw(img)
    # 边框
    d.rectangle([0, 0, 319, 479], outline=0, width=3)
    try:
        f_big = ImageFont.load_default(size=52)
        f_sm = ImageFont.load_default(size=28)
    except TypeError:
        f_big = f_sm = ImageFont.load_default()
    d.text((160, 60), "M1 PC", font=f_big, fill=0, anchor="mm")
    d.text((160, 130), "PRINT OK", font=f_big, fill=0, anchor="mm")
    d.text((160, 210), f"variant {variant}", font=f_sm, fill=0, anchor="mm")
    d.text((160, 260), "HPRT protocol", font=f_sm, fill=0, anchor="mm")
    d.text((160, 310), "reverse engineered", font=f_sm, fill=0, anchor="mm")
    # 测试条纹
    for i in range(0, 320, 8):
        d.line([(i, 360), (i, 400)], fill=0, width=4)
    d.text((160, 440), time.strftime("%H:%M:%S"), font=f_sm, fill=0, anchor="mm")
    # 打印机位约定（极性探针实测）：bit 1 = 加热(黑)。
    # PIL mode '1' 里黑像素(0)打包为 bit0，因此整体取反：内容→bit1(加热)，底色→bit0(白)
    return bytes(b ^ 0xFF for b in img.tobytes())

def build_payload(raster: bytes) -> bytes:
    import lzo
    out = bytearray()
    out += bytes([0x1B, 0x61, 0x02])            # 对齐（App 实录）
    rows = len(raster) // IMG_W_BYTES
    off = 0
    while off < rows:
        h = min(STRIP_ROWS, rows - off)
        chunk = raster[off * IMG_W_BYTES : (off + h) * IMG_W_BYTES]
        comp = lzo.compress(chunk, 1)[5:]   # 去掉 python-lzo 私有头(F0+4B BE长度)
        # python-lzo 兼容性校验
        assert lzo.decompress(comp, False, len(chunk)) == chunk, "LZO roundtrip failed"
        out += bytes([0x1D, 0x76, 0x30, 0x30])
        out += bytes([IMG_W_BYTES & 0xFF, (IMG_W_BYTES >> 8) & 0xFF])
        out += bytes([h & 0xFF, (h >> 8) & 0xFF])
        out += len(comp).to_bytes(4, "little")
        out += comp
        off += h
    out += bytes([0x1D, 0x66, 0xC0, 0x03])      # 走纸到下一张标签
    return bytes(out)

def xor(d: bytes, k: int) -> bytes:
    return bytes(x ^ k for x in d)

async def main(use_xor=True, variant=1, skip_handshake=False):
    from bleak import BleakScanner, BleakClient

    raster = make_label(variant)
    print(f"label raster: {len(raster)} bytes ({IMG_W_BYTES}B x {IMG_H_ROWS} rows)")
    payload = build_payload(raster)
    print(f"payload: {len(payload)} bytes")

    dev = await BleakScanner.find_device_by_address(MAC, timeout=15.0)
    if not dev:
        print("BLE device not found"); return False
    print("FOUND:", dev.name)

    def mk(tag):
        def cb(_h, d):
            print(f"  {tag} -> {hx(bytes(d))}")
        return cb

    async with BleakClient(dev, timeout=15) as client:
        print("CONNECTED, mtu =", client.mtu_size)
        await client.start_notify(CHR_N3, mk("FF03"))
        try:
            await client.start_notify(CHR_N1, mk("FF01"))
        except Exception as e:
            print("  FF01 subscribe failed (non-fatal):", e)
        await asyncio.sleep(0.5)

        key = 0
        if not skip_handshake:
            n, m = 11, 1
            key = (n + m) & 0xFF
            hs = bytes([0x1B, 0x1C, 0x73, 0x65, 0x74, 0x20, 0x6D, 0x6D, n, m])
            await client.write_gatt_char(CHR_WRITE, hs, response=True)
            print(f"[handshake] set mm {n} {m} (key={key})")
            await asyncio.sleep(2.0)
        else:
            print("[no handshake] sending plaintext raster directly")

        data = xor(payload, key) if use_xor else payload
        CH = 180
        t0 = time.time()
        for i in range(0, len(data), CH):
            await client.write_gatt_char(CHR_WRITE, data[i:i+CH], response=False)
            await asyncio.sleep(0.012)
        print(f"[print] sent {len(data)} bytes in {time.time()-t0:.1f}s (xor={use_xor}, key={key})")
        await asyncio.sleep(6)
        await client.stop_notify(CHR_N1); await client.stop_notify(CHR_N3)
    return True

if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--plain", action="store_true", help="不加密发送")
    p.add_argument("--skip-handshake", action="store_true", help="跳过握手直接发明文光栅")
    p.add_argument("--variant", type=int, default=1)
    a = p.parse_args()
    asyncio.run(main(use_xor=not a.plain, variant=a.variant, skip_handshake=a.skip_handshake))
    print("DONE — 请看打印机")
