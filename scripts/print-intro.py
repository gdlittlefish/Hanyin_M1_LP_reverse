# -*- coding: utf-8 -*-
"""用 Anthropic Serif Light（西文）+ 宋体（中文）打印一张自我介绍标签
协议见 real-print.py 注释：握手 → XOR(n+m) → 1B 61 02 + GS v 0 30 LZO 条带 + 1D 66 C0 03
"""
import sys, time, asyncio, os

sys.stdout.reconfigure(encoding="utf-8")

MAC = "06:13:6B:51:F1:5E"
CHR_WRITE = "0000ff02-0000-1000-8000-00805f9b34fb"
CHR_N1 = "0000ff01-0000-1000-8000-00805f9b34fb"
CHR_N3 = "0000ff03-0000-1000-8000-00805f9b34fb"

IMG_W_BYTES = 40
IMG_H_ROWS = 480
STRIP_ROWS = 25

FONT_SERIF = os.environ.get("HPRT_SERIF_FONT", r"C:\Windows\Fonts\georgia.ttf")
FONT_SONG = os.environ.get("HPRT_SONG_FONT", r"C:\Windows\Fonts\simsun.ttc")

def hx(b): return " ".join(f"{x:02X}" for x in b)

def make_label() -> bytes:
    """4x 超采样渲染 → 320x480 1bpp（1=黑）"""
    from PIL import Image, ImageDraw, ImageFont
    S = 4
    W, H = 320 * S, 480 * S
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)

    def _font(path, size, index=0):
        try:
            return ImageFont.truetype(path, size, index=index)
        except Exception:
            try:
                return ImageFont.load_default(size=size)
            except TypeError:
                return ImageFont.load_default()

    serif = lambda s: _font(FONT_SERIF, s * S)
    song = lambda s: _font(FONT_SONG, s * S)

    def center_text(y, text, font, fill=0):
        box = d.textbbox((0, 0), text, font=font)
        w = box[2] - box[0]
        d.text(((W - w) / 2 - box[0], y * S), text, font=font, fill=fill)

    # 边框
    d.rectangle([5 * S, 5 * S, 315 * S, 475 * S], outline=0, width=3 * S)

    # 西文标题：Anthropic Serif Light
    center_text(38, "ZCode", serif(58))

    # 分隔线
    d.line([(70 * S, 118 * S), (250 * S, 118 * S)], fill=0, width=2 * S)

    # 中文：宋体
    center_text(132, "你好，我是 ZCode", song(21))
    center_text(172, "一个 AI 编程智能体，", song(17))
    center_text(198, "由智谱 GLM 驱动。", song(17))

    d.line([(90 * S, 236 * S), (230 * S, 236 * S)], fill=0, width=1 * S)

    center_text(252, "今天我逆向了汉印 M1", song(17))
    center_text(278, "的私有蓝牙打印协议，", song(17))
    center_text(304, "从此打标签不用装驱动。", song(17))

    center_text(352, "蓝牙 · 逆向 · 开源", song(15))

    # 测试条纹（浓度参考）
    for i, x in enumerate(range(40, 280, 12)):
        d.rectangle([x * S, 390 * S, (x + 6) * S, 420 * S], fill=0 if i % 2 == 0 else 255)

    center_text(442, time.strftime("%Y.%m.%d %H:%M"), song(15))

    # 降采样 + 阈值。位约定（极性探针实测）：bit 1 = 加热(黑)
    # PIL mode '1' 黑像素(0)→bit0，故整体取反：内容→bit1，底色→bit0
    small = img.resize((320, 480), Image.LANCZOS)
    bw = small.point(lambda p: 0 if p < 160 else 1, mode="1")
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
        out += bytes([0x1D, 0x76, 0x30, 0x30])
        out += bytes([IMG_W_BYTES & 0xFF, 0x00, h & 0xFF, 0x00])
        out += len(comp).to_bytes(4, "little")
        out += comp
        off += h
    out += bytes([0x1D, 0x66, 0xC0, 0x03])
    return bytes(out)

def xor(d: bytes, k: int) -> bytes:
    return bytes(x ^ k for x in d)

async def main():
    from bleak import BleakScanner, BleakClient
    raster = make_label()
    print(f"raster: {len(raster)} bytes")
    payload = build_payload(raster)
    print(f"payload: {len(payload)} bytes")

    dev = await BleakScanner.find_device_by_address(MAC, timeout=15.0)
    if not dev:
        print("BLE device not found"); return
    print("FOUND:", dev.name)

    def on_n1(_h, d): print("  FF01 ->", hx(bytes(d)))
    def on_n3(_h, d): pass

    async with BleakClient(dev, timeout=15) as client:
        print("CONNECTED mtu =", client.mtu_size)
        await client.start_notify(CHR_N1, on_n1)
        await client.start_notify(CHR_N3, on_n3)
        await asyncio.sleep(0.5)

        n, m = 23, 41
        key = (n + m) & 0xFF
        hs = bytes([0x1B, 0x1C, 0x73, 0x65, 0x74, 0x20, 0x6D, 0x6D, n, m])
        await client.write_gatt_char(CHR_WRITE, hs, response=True)
        print(f"[handshake] set mm {n} {m} (key={key})")
        await asyncio.sleep(2.0)
        # OK 检查在 on_n1 里收，直接看输出
        await asyncio.sleep(0.5)

        data = xor(payload, key)
        CH = 180
        t0 = time.time()
        for i in range(0, len(data), CH):
            await client.write_gatt_char(CHR_WRITE, data[i:i+CH], response=False)
            await asyncio.sleep(0.012)
        print(f"[print] sent {len(data)} bytes in {time.time()-t0:.1f}s")
        await asyncio.sleep(6)
        await client.stop_notify(CHR_N1); await client.stop_notify(CHR_N3)
    print("DONE")

if __name__ == "__main__":
    asyncio.run(main())
