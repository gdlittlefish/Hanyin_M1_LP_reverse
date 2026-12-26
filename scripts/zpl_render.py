# -*- coding: utf-8 -*-
"""文本 ZPL 指令 → 1bpp 光栅渲染器

让 ZPLab / LabelForge / 任何 ZPL 设计软件输出的指令式标签能在 M1 上打印。
支持: ^FO ^FT ^A0 ^FD ^FS ^BC ^B3 ^BE ^BQ ^BY ^GB ^GF ^FR ^PW ^LL ^PQ ^LH ^CI

输出约定与 hprt_core 一致：320x480，bit 1 = 加热(黑)。
"""
import os
import re
from PIL import Image, ImageDraw, ImageFont

# 命令名：2 字母优先，其次 1 字母
_CMD2 = {
    "XA", "XZ", "PW", "LL", "LH", "LT", "FO", "FT", "FD", "FS", "GB", "GE", "GC", "GS",
    "BY", "MD", "MN", "MM", "PQ", "PM", "PR", "FX", "CI", "SZ", "BQ", "BC",
    "B3", "B2", "BE", "BK", "FR", "FW", "FB", "GF", "XF", "XG", "JM", "JZ",
    "CF", "CT", "CW", "CV", "SL", "SN", "TA",
}

FONT_SONG = r"C:\Windows\Fonts\simsun.ttc"
FONT_YAHEI = r"C:\Windows\Fonts\msyh.ttc"
FONT_SERIF = os.environ.get("HPRT_SERIF_FONT", r"C:\Windows\Fonts\georgia.ttf")


def parse_cmds(zpl: str):
    """把 ZPL 拆成 (命令名, 参数串) 序列"""
    i, n = 0, len(zpl)
    while i < n:
        if zpl[i] != "^":
            i += 1
            continue
        j = i + 1
        # 命令名：2 个字母优先
        if j + 1 < n and (zpl[j:j + 2] in _CMD2):
            name = zpl[j:j + 2]
            j += 2
        elif j < n and zpl[j].isalpha():
            name = zpl[j].upper()
            j += 1
        else:
            i = j
            continue
        # 参数：到下一个 ^ 或 ~
        k = j
        while k < n and zpl[k] not in "^~":
            k += 1
        yield name, zpl[j:k]
        i = k


def _num(s, default=0):
    try:
        return int(float(s))
    except (ValueError, TypeError):
        return default


def _unescape(s: str) -> str:
    """ZPL ^FD 转义：\\& 换行、\\\\ 反斜杠、\\_ 空格"""
    return s.replace("\\&", "\n").replace("\\\\", "\x00BSLASH\x00").replace("\\_", " ").replace("\x00BSLASH\x00", "\\")


def _zpl_char_width(ch: str, font_h: int) -> float:
    """ZPL 等宽度量：全角字符 = 字高，ASCII ≈ 0.55 字高（与固件/设计器一致）"""
    return font_h if ord(ch) > 127 else font_h * 0.55


def _wrap_lines(text: str, font, max_w: int, max_lines: int = 0):
    """按实际字体像素宽度折行（保证每行渲染后不被裁）

    max_lines <= 0 时不限制行数——内容完整性优先于 ^FB 的行数声明，
    因为 Pillow 的字体度量与打印机固件不同，硬套行数会丢字。
    """
    from PIL import ImageDraw as _ID

    probe_img = Image.new("L", (10, 10), 255)
    d = _ID.Draw(probe_img)

    def width_of(s):
        try:
            return d.textlength(s, font=font)
        except Exception:
            return len(s) * 10

    tol = max_w          # 严格不超块宽，避免右侧被裁
    out = []
    for para in text.split("\n"):
        if not para:
            out.append("")
            continue
        cur = ""
        for ch in para:
            cand = cur + ch
            if cur and width_of(cand) > tol:
                out.append(cur)
                cur = ch
            else:
                cur = cand
        out.append(cur)

    # 单字符标点行合并回上一行（避免标点独占一行）
    PUNCT = "、，。；：！？）」』】,.;:!?)]}"
    merged = []
    for ln in out:
        if merged and len(ln) == 1 and ln in PUNCT:
            merged[-1] += ln
        else:
            merged.append(ln)

    if max_lines and max_lines > 0:
        merged = merged[:max_lines]
    return merged


def _render_block(text: str, font, font_h: int, block_w: int, max_lines: int,
                  spacing: int, justify: str) -> Image.Image:
    """把多行文本块渲染成一张横向图像（未旋转）

    行高 = 字高（ZPL 语义）；块高额外加字形下探量，避免最后一行底部被裁。
    """
    from PIL import ImageDraw as _ID

    lines = _wrap_lines(text, font, block_w, 0)   # 不限行数，保证内容完整
    line_h = max(8, font_h) + max(0, spacing)
    try:
        asc, desc = font.getmetrics()
        glyph_h = asc + desc
    except Exception:
        glyph_h = line_h
    n = max(1, len(lines))
    h = line_h * (n - 1) + max(line_h, glyph_h) + 2   # 保证最后一行完整
    w = max(1, block_w)
    blk = Image.new("L", (w, h), 255)
    d = _ID.Draw(blk)
    for i, ln in enumerate(lines):
        if not ln:
            continue
        lw = d.textlength(ln, font=font)
        if justify in ("C", "c"):
            dx = max(0, (w - lw) / 2)
        elif justify in ("R", "r"):
            dx = max(0, w - lw)
        else:
            dx = 0
        d.text((dx, i * line_h), ln, font=font, fill=0)
    return blk


def _paste_block_centered(img: Image.Image, blk: Image.Image, direction: str):
    """旋转后居中放置文本块（视觉模式：与设计器画布预览一致）"""
    if direction in ("", "N", None):
        rot = blk
    elif direction == "R":
        rot = blk.rotate(90, expand=True)
    elif direction == "I":
        rot = blk.rotate(180, expand=True)
    elif direction == "B":
        rot = blk.rotate(-90, expand=True)
    else:
        rot = blk

    W, H = img.size
    if rot.width > W:
        s = W / rot.width
        rot = rot.resize((W, max(1, int(rot.height * s))), Image.LANCZOS)
    if rot.height > H:
        s = H / rot.height
        rot = rot.resize((max(1, int(rot.width * s)), H), Image.LANCZOS)

    img.paste(rot, ((W - rot.width) // 2, (H - rot.height) // 2))


def _paste_block(img: Image.Image, x: int, y: int, blk: Image.Image, direction: str):
    """按字段方向贴文本块

    设计器（ZPLab 等）的预览常不严格遵守 ^FB 宽度的物理限制，导致按 ZPL 语义
    渲染出的块超出标签。这里以视觉一致优先：超出画布时等比缩放并居中。
    """
    if direction in ("", "N", None):
        rot, px, py = blk, x, y
    elif direction == "R":
        rot = blk.rotate(90, expand=True)
        px, py = x, y - rot.height
    elif direction == "I":
        rot = blk.rotate(180, expand=True)
        px, py = x - rot.width, y - rot.height
    elif direction == "B":
        rot = blk.rotate(-90, expand=True)
        px, py = x, y
    else:
        rot, px, py = blk, x, y

    W, H = img.size
    # 超出画布 -> 等比缩小到放得下
    avail_w = max(1, W - max(0, px))
    avail_h = max(1, H - max(0, py))
    scale = 1.0
    if rot.width > avail_w:
        scale = min(scale, avail_w / rot.width)
    if rot.height > avail_h:
        scale = min(scale, avail_h / rot.height)
    if scale < 1.0:
        rot = rot.resize((max(1, int(rot.width * scale)), max(1, int(rot.height * scale))),
                         Image.LANCZOS)

    # 位置夹紧到画布内
    px = max(0, min(px, W - rot.width))
    py = max(0, min(py, H - rot.height))
    img.paste(rot, (px, py))


def _draw_text(img: Image.Image, x: int, y: int, text: str, font, direction: str = "N"):
    """按 ZPL 字段方向绘制文字

    N=水平向右, R=90°(向上), I=180°(向左), B=270°(向下)
    锚点遵循 ZPL: N=左上, R=左下, I=右下, B=右上
    """
    draw = ImageDraw.Draw(img)
    if direction in ("", "N", None):
        draw.text((x, y), text, font=font, fill=0)
        return

    # 先渲染到临时画布
    probe = ImageDraw.Draw(img)
    bbox = probe.textbbox((0, 0), text, font=font)
    w = max(1, bbox[2] - bbox[0])
    h = max(1, bbox[3] - bbox[1])
    tmp = Image.new("L", (w + 2, h + 2), 255)
    ImageDraw.Draw(tmp).text((1 - bbox[0], 1 - bbox[1]), text, font=font, fill=0)

    if direction == "R":      # 90°：文字自下而上
        rot = tmp.rotate(90, expand=True)     # Pillow 逆时针 90°：首字落到底部
        img.paste(rot, (x, y - rot.height))
    elif direction == "I":    # 180°
        rot = tmp.rotate(180, expand=True)
        img.paste(rot, (x - rot.width, y - rot.height))
    elif direction == "B":    # 270°：文字自上而下
        # ZPLab 等设计器以 ^FO 作为未旋转字段的左上角基准
        rot = tmp.rotate(-90, expand=True)    # 顺时针 90°：首字落在顶部
        img.paste(rot, (x, y))
    else:
        draw.text((x, y), text, font=font, fill=0)


def _font_for(text: str, px: int):
    """含中文用微软雅黑（度量接近 ZPLab 预览），纯西文用 Anthropic Serif"""
    px = max(6, min(px, 400))
    if any(ord(c) > 127 for c in text):
        path = FONT_YAHEI if os.path.exists(FONT_YAHEI) else FONT_SONG
    else:
        path = FONT_SERIF
    try:
        return ImageFont.truetype(path, px)
    except Exception:
        try:
            return ImageFont.truetype(FONT_SONG, px, index=0)
        except Exception:
            try:
                return ImageFont.load_default(size=px)
            except TypeError:
                return ImageFont.load_default()


def _draw_code128(data: str, module_w: int, height: int) -> Image.Image | None:
    try:
        from barcode import Code128
        from barcode.writer import ImageWriter

        code = Code128(data, writer=ImageWriter())
        img = code.render(
            {"module_width": max(0.15, module_w * 0.35), "module_height": height / 6.0,
             "quiet_zone": 1.0, "write_text": False, "font_size": 1},
        )
        return img.convert("L")
    except Exception as e:
        print(f"  [zpl] Code128 failed: {e}")
        return None


def _draw_code39(data: str, module_w: int, height: int) -> Image.Image | None:
    try:
        from barcode import Code39
        from barcode.writer import ImageWriter

        code = Code39(data, writer=ImageWriter(), add_checksum=False)
        img = code.render(
            {"module_width": max(0.15, module_w * 0.35), "module_height": height / 6.0,
             "quiet_zone": 1.0, "write_text": False, "font_size": 1},
        )
        return img.convert("L")
    except Exception as e:
        print(f"  [zpl] Code39 failed: {e}")
        return None


def _draw_qr(data: str, size_px: int) -> Image.Image | None:
    try:
        import qrcode

        qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M,
                           box_size=1, border=0)
        qr.add_data(data)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white").convert("L")
        return img.resize((size_px, size_px), Image.NEAREST)
    except Exception as e:
        print(f"  [zpl] QR failed: {e}")
        return None


def render(zpl, pw: int = 320, ll: int = 480):
    """渲染 ZPL，返回 (raster_bytes, pw, ll, copies)

    raster: 1bpp 打包，bit1=黑/加热
    zpl 可为 str 或 bytes（bytes 按 UTF-8 优先解码，失败回退 latin-1）
    """
    if isinstance(zpl, bytes):
        try:
            text = zpl.decode("utf-8")
        except UnicodeDecodeError:
            text = zpl.decode("latin-1", errors="replace")
    else:
        text = zpl

    # 先扫一遍确定画布尺寸和份数
    for name, params in parse_cmds(text):
        if name == "PW":
            pw = max(8, _num(params.split(",")[0], pw))
        elif name == "LL":
            ll = max(8, _num(params.split(",")[0], ll))

    copies = 1
    m = re.search(r"\^PQ(\d+)", text)
    if m:
        copies = max(1, int(m.group(1)))

    img = Image.new("L", (pw, ll), 255)
    draw = ImageDraw.Draw(img)

    x = y = 0
    fh = fw = 30            # ^A0 字体高/宽（点）
    font_dir = "N"          # ^A 的方向字符：N/R/I/B
    by_w, by_ratio, by_h = 2, 3, 50   # ^BY 条码参数
    bc_kind = None          # 当前条码类型
    fb = None               # ^FB 文本块参数 (width, lines, spacing, justify)
    pending = ""            # ^FD 暂存
    pending_bc = None       # ^FD 前声明的条码类型

    def flush_field(data: str):
        nonlocal x, y, pending_bc
        if not data:
            pending_bc = None
            return
        if pending_bc == "BQ":
            size = max(fh * 4, by_h)
            im = _draw_qr(data, size)
            if im:
                img.paste(im.convert("L"), (x, y))
        elif pending_bc in ("BC", "B3"):
            im = (_draw_code128 if pending_bc == "BC" else _draw_code39)(data, by_w, by_h)
            if im:
                # 缩放到目标高度
                w = max(1, int(im.width * (by_h / max(1, im.height))))
                im = im.resize((w, by_h), Image.LANCZOS)
                img.paste(im.convert("L"), (x, y))
        else:
            # 普通文本：先解 ZPL 转义（\& 换行等）
            data = _unescape(data)
            font = _font_for(data, fh)
            if fb is not None:
                bw, blines, bspace, bjust = fb
                # 视觉模式：设计器的 ^FB 宽度常与其画布预览不符，按标签可用空间重算
                # 预留 8% 边距，保证内容完整且居中
                axis = ll if font_dir in ("R", "B") else pw     # 书写方向的可用长度
                eff_w = max(bw, int(axis * 0.92))
                blk = _render_block(data, font, fh, eff_w, 0, bspace, bjust)
                _paste_block_centered(img, blk, font_dir)
            else:
                _draw_text(img, x, y, data, font, font_dir)
        pending_bc = None

    for name, params in parse_cmds(text):
        p = params
        if name in ("XA", "XZ", "MD", "MN", "MM", "LH", "LT", "CI", "PR", "PM",
                    "JM", "JZ", "CF", "CT", "CW", "CV", "SL", "SN", "TA", "XF", "XG"):
            continue
        elif name in ("FO", "FT"):
            parts = p.split(",")
            x = _num(parts[0], 0) if len(parts) > 0 else 0
            y = _num(parts[1], 0) if len(parts) > 1 else 0
        elif name == "A":
            # 参数形如 "0N,30,30"（字体ID+方向, 高, 宽）
            bits = p.split(",")
            if bits and bits[0]:
                d = bits[0][-1].upper()
                if d in ("N", "R", "I", "B"):
                    font_dir = d
            if len(bits) >= 2:
                fh = _num(bits[1], fh) or fh
            if len(bits) >= 3:
                fw = _num(bits[2], fw) or fw
        elif name == "BY":
            bits = p.split(",")
            by_w = _num(bits[0], by_w) or by_w
            if len(bits) > 1:
                by_ratio = _num(bits[1], by_ratio) or by_ratio
            if len(bits) > 2:
                by_h = _num(bits[2], by_h) or by_h
        elif name == "BC":
            bc_kind = "BC"
            bits = p.split(",")
            if len(bits) > 1 and _num(bits[1], 0):
                by_h = _num(bits[1], by_h)
        elif name == "B3":
            bc_kind = "B3"
            bits = p.split(",")
            if len(bits) > 1 and _num(bits[1], 0):
                by_h = _num(bits[1], by_h)
        elif name == "BQ":
            bc_kind = "BQ"
            bits = p.split(",")
            if len(bits) > 2 and _num(bits[2], 0):
                by_h = max(by_h, _num(bits[2], 0) * 10)
        elif name == "BE":
            bc_kind = "BC"   # EAN13 先用 Code128 近似
        elif name == "BY":
            pass
        elif name == "GB":
            bits = p.split(",")
            w = _num(bits[0], 0)
            h = _num(bits[1], 0)
            t = _num(bits[2], 1) if len(bits) > 2 else 1
            if w > 0 and h > 0:
                if t >= max(w, h):
                    draw.rectangle([x, y, x + w, y + h], fill=0)
                else:
                    draw.rectangle([x, y, x + w, y + h], outline=0, width=max(1, t))
        elif name == "GF":
            # ^GFa,ttl,bpl,rows,<data>
            m = re.match(r"([ABC])?,(\d+),(\d+),(\d+),?", p)
            if m:
                comp, ttl, bpl, rows = m.group(1) or "A", int(m.group(2)), int(m.group(3)), int(m.group(4))
                body = p[m.end():]
                if comp == "A":
                    hexs = re.sub(r"[^0-9A-Fa-f]", "", body)[: ttl * 2]
                    raw = bytes.fromhex(hexs) if hexs else b""
                else:
                    raw = body.encode("latin-1", errors="replace")[:ttl]
                for r in range(rows):
                    yy = y + r
                    if yy >= ll:
                        break
                    for cb in range(bpl):
                        idx = r * bpl + cb
                        byte = raw[idx] if idx < len(raw) else 0
                        if not byte:
                            continue
                        for bit in range(8):
                            if byte & (0x80 >> bit):
                                xx = x + cb * 8 + bit
                                if xx < pw:
                                    draw.point((xx, yy), fill=0)
        elif name == "FB":
            # ^FB width,lines,space,justify,hanging_indent
            bits = p.split(",")
            bw = _num(bits[0], 0) if len(bits) > 0 else 0
            blines = _num(bits[1], 0) if len(bits) > 1 else 0
            bspace = _num(bits[2], 0) if len(bits) > 2 else 0
            bjust = (bits[3][:1] if len(bits) > 3 and bits[3] else "L").upper()
            fb = (bw if bw > 0 else 320, blines, bspace, bjust)
        elif name == "FR":
            pass
        elif name == "FD":
            pending = p
        elif name == "FS":
            pending_bc = bc_kind
            flush_field(pending)
            pending = ""
            bc_kind = None
            fb = None      # ^FB 是字段级属性，字段结束即失效
        elif name in ("B2", "BK"):
            print(f"  [zpl] barcode ^{name} not supported, skipped")
            bc_kind = None
        else:
            pass

    # 收尾：统计黑点
    bw = img.point(lambda v: 0 if v < 128 else 255, mode="L").convert("1")
    raster = bytes(b ^ 0xFF for b in bw.tobytes())   # 取反：白底黑字
    return raster, pw, ll, copies
