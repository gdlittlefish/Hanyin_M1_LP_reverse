# -*- coding: utf-8 -*-
"""HPRT M1 打印核心库（供脚本与 MCP server 共用）

协议要点（详见 hprt_gateway.py / memory）：
  - 1bpp 光栅，bit 1 = 加热(黑)，宽 40 字节 = 320 点，高 480 行 = 60mm @203dpi
  - 帧格式: 1B 61 02 + N×[GS v 0 30 + xL xH yL yH + clen(LE32) + LZO1X-1] + 1D 66 C0 03
  - USB 通道（首选）: Windows 打印队列 RAW 直发，无需握手/加密
"""
import os
import sys

IMPORT_DIR = os.path.dirname(os.path.abspath(__file__))
if IMPORT_DIR not in sys.path:
    sys.path.insert(0, IMPORT_DIR)

IMG_W = 320
IMG_H = 480
IMG_W_BYTES = IMG_W // 8      # 40
STRIP_ROWS = 25
DEFAULT_USB_PRINTER = "HPRT M1 USB"

FONT_SERIF = os.environ.get("HPRT_SERIF_FONT", r"C:\Windows\Fonts\georgia.ttf")
FONT_SONG = os.environ.get("HPRT_SONG_FONT", r"C:\Windows\Fonts\simsun.ttc")


def _log(msg: str) -> None:
    """MCP stdio 模式下 stdout 属于协议通道，日志一律走 stderr"""
    print(msg, file=sys.stderr, flush=True)


# ---------- 图片 → 光栅 ----------
def load_image_any(path: str):
    """加载图片；支持 PDF（取第一页，按 203dpi 栅格化）

    ZPLab / Inkscape / Word 等导出的 PDF 可直接打印，排版与源软件 100% 一致。
    """
    from PIL import Image

    if path.lower().endswith(".pdf"):
        import pymupdf
        doc = pymupdf.open(path)
        if doc.page_count < 1:
            raise ValueError(f"PDF 没有页面: {path}")
        page = doc.load_page(0)
        # 以 203dpi 渲染（标签按实际毫米尺寸排版时得到 320x480）
        pix = page.get_pixmap(dpi=203)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        doc.close()
        return img.convert("L")
    return Image.open(path).convert("L")


def image_to_raster(
    path: str,
    rotate: int = 0,
    brightness: float = 1.0,
    crop_x: int | None = None,
    dither: bool = True,
    threshold: int = 160,
    fit: str = "cover",
    invert: bool = False,
) -> bytes:
    """把图片转成 M1 光栅（320x480，bit1=黑）

    rotate: 顺时针 0/90/180/270
    brightness: >1 提亮，<1 压暗
    crop_x: cover 模式下裁剪窗口的水平偏移（None=居中）
    dither: True=Floyd-Steinberg 抖动（照片），False=阈值（线条/文字图）
    fit: cover=填满画面并裁边, contain=完整图片+白边
    invert: 反色
    """
    from PIL import Image, ImageOps

    img = load_image_any(path)
    if rotate:
        img = img.rotate(-rotate, expand=True)

    W, H = img.size
    if fit == "contain":
        scale = min(IMG_W / W, IMG_H / H)
        nw, nh = max(1, int(W * scale)), max(1, int(H * scale))
        img = img.resize((nw, nh), Image.LANCZOS)
        canvas = Image.new("L", (IMG_W, IMG_H), 255)
        canvas.paste(img, ((IMG_W - nw) // 2, (IMG_H - nh) // 2))
        img = canvas
    else:  # cover
        scale = max(IMG_W / W, IMG_H / H)
        nw, nh = max(1, int(W * scale + 0.5)), max(1, int(H * scale + 0.5))
        img = img.resize((nw, nh), Image.LANCZOS)
        left = (nw - IMG_W) // 2 if crop_x is None else max(0, min(crop_x, nw - IMG_W))
        top = (nh - IMG_H) // 2
        img = img.crop((left, top, left + IMG_W, top + IMG_H))

    img = ImageOps.autocontrast(img, cutoff=1)
    if brightness != 1.0:
        img = img.point(lambda p: max(0, min(255, int(p * brightness))))

    if invert:
        img = img.point(lambda p: 255 - p)

    if dither:
        bw = img.convert("1", dither=Image.Dither.FLOYDSTEINBERG)
    else:
        bw = img.point(lambda p: 0 if p < threshold else 255, mode="L").convert("1")

    # PIL mode "1": 白=bit1 / 黑=bit0；打印机 bit1=加热(黑) → 必须整体取反
    return bytes(b ^ 0xFF for b in bw.tobytes())


# ---------- 文字标签 → 光栅 ----------
def text_label_to_raster(
    title: str,
    lines: list[str],
    footer: str = "",
    title_size: int = 54,
    line_size: int = 21,
    border: bool = True,
) -> bytes:
    """标题用 Anthropic Serif，正文用宋体，4x 超采样渲染"""
    from PIL import Image, ImageDraw, ImageFont

    S = 4
    W, H = IMG_W * S, IMG_H * S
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

    serif = _font(FONT_SERIF, title_size * S)
    song = _font(FONT_SONG, line_size * S)

    def center(y, text, font):
        box = d.textbbox((0, 0), text, font=font)
        d.text(((W - (box[2] - box[0])) / 2 - box[0], y * S), text, font=font, fill=0)

    if border:
        d.rectangle([5 * S, 5 * S, (IMG_W - 5) * S, (IMG_H - 5) * S], outline=0, width=3 * S)

    y = 40
    if title:
        center(y, title, serif)
        y += int(title_size * 1.35)
        d.line([(70 * S, y * S), ((IMG_W - 70) * S, y * S)], fill=0, width=2 * S)
        y += 26

    for line in lines:
        if y > IMG_H - 70:
            break
        center(y, line, song)
        y += int(line_size * 1.55)

    if footer:
        center(IMG_H - 52, footer, song)

    small = img.resize((IMG_W, IMG_H), Image.LANCZOS)
    bw = small.point(lambda p: 0 if p < 160 else 255, mode="L").convert("1")
    # PIL mode "1": 白=bit1；打印机 bit1=加热(黑) → 取反得到白底黑字
    return bytes(b ^ 0xFF for b in bw.tobytes())


# ---------- 光栅 → 协议帧 ----------
def build_frame(raster: bytes, row_bytes: int = IMG_W_BYTES) -> bytes:
    import lzo

    rows = len(raster) // row_bytes
    frame = bytearray([0x1B, 0x61, 0x02])
    off = 0
    while off < rows:
        h = min(STRIP_ROWS, rows - off)
        chunk = raster[off * row_bytes : (off + h) * row_bytes]
        comp = lzo.compress(chunk, 1)[5:]   # 去掉 python-lzo 私有头
        frame += bytes([0x1D, 0x76, 0x30, 0x30])
        frame += bytes([row_bytes & 0xFF, (row_bytes >> 8) & 0xFF, h & 0xFF, (h >> 8) & 0xFF])
        frame += len(comp).to_bytes(4, "little")
        frame += comp
        off += h
    frame += bytes([0x1D, 0x66, 0xC0, 0x03])
    return bytes(frame)


# ---------- 输出 ----------
def usb_print(payload: bytes, printer: str = DEFAULT_USB_PRINTER, copies: int = 1) -> None:
    from usb_raw import raw_print

    for i in range(max(1, copies)):
        raw_print(printer, payload, "HPRT M1 job")
        if copies > 1 and i < copies - 1:
            import time
            time.sleep(0.6)


def printer_status(printer: str = DEFAULT_USB_PRINTER) -> dict:
    import subprocess

    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         f"$p = Get-Printer -Name '{printer}' -ErrorAction SilentlyContinue; "
         f"if ($p) {{ \"$($p.Name)|$($p.PortName)|$($p.PrinterStatus)\" }} else {{ 'MISSING' }}"],
        capture_output=True, text=True, timeout=30,
    )
    info = (out.stdout or "").strip()
    if info == "MISSING" or not info:
        return {"ok": False, "printer": printer, "detail": "print queue not found"}
    name, port, status = (info.split("|") + ["", "", ""])[:3]
    return {"ok": status.lower() == "normal", "printer": name, "port": port, "status": status}
