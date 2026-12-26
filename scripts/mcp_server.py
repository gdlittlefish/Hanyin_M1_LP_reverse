#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""HPRT M1 标签打印机 MCP Server

把逆向得到的私有打印协议封装成 agent 可调用的工具：
  - print_image        打印任意图片（照片/截图/logo）
  - print_text_label   打印文字标签（Anthropic Serif + 宋体）
  - print_zpl          透传 ZPL 标签（经网关翻译）
  - render_preview     只生成预览 PNG，不打印
  - printer_status     查看打印机队列状态

传输：默认 USB（Windows 打印队列 RAW 直发，稳定无休眠）。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from mcp.server.fastmcp import FastMCP  # noqa: E402

import hprt_core as core  # noqa: E402

mcp = FastMCP("hprt-m1-printer")

PREVIEW_DIR = os.path.join(HERE, "analysis", "mcp-previews")


def _resolve(path: str) -> str:
    p = path.strip().strip('"').strip("'")
    if not os.path.isabs(p):
        p = os.path.join(HERE, p)
    if not os.path.isfile(p):
        raise FileNotFoundError(f"图片不存在: {p}")
    return p


def _save_preview(raster: bytes, tag: str) -> str:
    from PIL import Image

    os.makedirs(PREVIEW_DIR, exist_ok=True)
    im = Image.frombytes("1", (core.IMG_W, core.IMG_H), raster)
    # bit1=黑 → 预览时反转显示成白底黑字
    im = im.point(lambda v: 0 if v else 255).convert("L")
    out = os.path.join(PREVIEW_DIR, f"{tag}.png")
    im.resize((core.IMG_W * 2, core.IMG_H * 2), Image.NEAREST).save(out)
    return out


@mcp.tool()
def print_image(
    path: str,
    rotate: int = 0,
    brightness: float = 1.0,
    fit: str = "cover",
    crop_x: int | None = None,
    dither: bool = True,
    copies: int = 1,
) -> str:
    """打印任意图片到 HPRT M1 标签打印机（40x60mm，203dpi，黑白热敏）。

    Args:
        path: 图片文件绝对路径（jpg/png/webp/bmp 等）。
        rotate: 顺时针旋转角度，0/90/180/270。横版照片装竖版标签时常用 90。
        brightness: 亮度系数，1.0 原样，1.2~1.4 提亮（热敏打照片推荐 1.3）。
        fit: cover=填满标签并裁边（默认）；contain=完整图片+白边。
        crop_x: fit=cover 时裁剪窗口的水平偏移像素（None=居中）。
        dither: True=Floyd-Steinberg 抖动，适合照片；False=阈值，适合线条图/logo。
        copies: 打印份数。
    """
    try:
        src = _resolve(path)
        raster = core.image_to_raster(
            src, rotate=rotate, brightness=brightness, crop_x=crop_x,
            dither=dither, fit=fit,
        )
        payload = core.build_frame(raster)
        core.usb_print(payload, copies=copies)
        return (f"✅ 已打印 {os.path.basename(src)}\n"
                f"   参数: rotate={rotate} brightness={brightness} fit={fit} dither={dither}\n"
                f"   数据: {len(payload)} 字节，{copies} 份，经 USB 队列 {core.DEFAULT_USB_PRINTER}")
    except Exception as e:
        return f"❌ 打印失败: {type(e).__name__}: {e}"


@mcp.tool()
def print_text_label(
    title: str,
    lines: list[str] | None = None,
    footer: str = "",
    title_size: int = 54,
    line_size: int = 21,
    copies: int = 1,
) -> str:
    """打印一张文字标签（西文标题用 Anthropic Serif Light，正文用宋体）。

    Args:
        title: 大标题（西文效果最好）。
        lines: 正文行列表，中文自动用宋体渲染。
        footer: 底部小字（可选，常见放日期/编号）。
        title_size: 标题字号（像素），默认 54。
        line_size: 正文字号（像素），默认 21。
        copies: 打印份数。
    """
    try:
        lines = lines or []
        raster = core.text_label_to_raster(
            title, lines, footer, title_size=title_size, line_size=line_size,
        )
        payload = core.build_frame(raster)
        core.usb_print(payload, copies=copies)
        return (f"✅ 已打印标签「{title}」\n"
                f"   正文 {len(lines)} 行，{len(payload)} 字节，{copies} 份")
    except Exception as e:
        return f"❌ 打印失败: {type(e).__name__}: {e}"


@mcp.tool()
def print_zpl(zpl: str, copies: int = 1) -> str:
    """透传一段 ZPL 标签代码打印（^XA ... ^XZ），经网关翻译成 M1 光栅。

    适用于已有 ZPL 模板的场景；支持 ^PW/^LL/^PQ/^FO/^GFA 等核心指令。
    """
    try:
        import hprt_gateway as gw

        data = zpl.encode("latin-1", errors="replace")
        jobs = gw.parse_zpl_to_rasters(data)
        count = 0
        for raster, row_bytes, job_copies in jobs:
            if row_bytes != core.IMG_W_BYTES:
                # 宽度适配 320 点
                rows = len(raster) // row_bytes
                fixed = bytearray()
                if row_bytes > core.IMG_W_BYTES:
                    cut = (row_bytes - core.IMG_W_BYTES) // 2
                    for r in range(rows):
                        fixed += raster[r * row_bytes + cut: r * row_bytes + cut + core.IMG_W_BYTES]
                else:
                    pad = core.IMG_W_BYTES - row_bytes
                    left, right = pad // 2, pad - pad // 2
                    for r in range(rows):
                        fixed += b"\x00" * left + raster[r * row_bytes:(r + 1) * row_bytes] + b"\x00" * right
                raster, row_bytes = bytes(fixed), core.IMG_W_BYTES
            payload = core.build_frame(raster, row_bytes)
            core.usb_print(payload, copies=job_copies * max(1, copies))
            count += 1
        return f"✅ 已打印 ZPL 标签（{count} 页）"
    except Exception as e:
        return f"❌ ZPL 打印失败: {type(e).__name__}: {e}"


@mcp.tool()
def render_preview(
    path: str,
    rotate: int = 0,
    brightness: float = 1.0,
    fit: str = "cover",
    crop_x: int | None = None,
    dither: bool = True,
) -> str:
    """只生成打印预览 PNG（2 倍放大），不消耗标签纸。先预览确认再 print_image。"""
    try:
        src = _resolve(path)
        raster = core.image_to_raster(
            src, rotate=rotate, brightness=brightness, crop_x=crop_x,
            dither=dither, fit=fit,
        )
        out = _save_preview(raster, f"preview_{abs(hash((src, rotate, brightness, fit, crop_x)))}")
        return f"🖼 预览已生成: {out}"
    except Exception as e:
        return f"❌ 预览失败: {type(e).__name__}: {e}"


@mcp.tool()
def printer_status() -> str:
    """查看 HPRT M1 打印机队列状态（USB 通道是否可用）。"""
    try:
        st = core.printer_status()
        if not st["ok"] and st.get("detail"):
            return f"⚠️ 打印机队列不可用: {st['detail']}"
        icon = "✅" if st["ok"] else "⚠️"
        return (f"{icon} 打印机: {st.get('printer')}\n"
                f"   端口: {st.get('port')}  (USB001 = 标准 USB 打印机类)\n"
                f"   状态: {st.get('status')}")
    except Exception as e:
        return f"❌ 状态查询失败: {type(e).__name__}: {e}"


if __name__ == "__main__":
    mcp.run()
