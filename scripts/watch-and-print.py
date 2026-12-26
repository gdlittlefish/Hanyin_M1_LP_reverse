# -*- coding: utf-8 -*-
"""标签文件夹监听打印服务

ZPLab（或任何设计软件）把 PDF/PNG 导出到监听目录，本服务自动：
  1. 等文件写完（大小稳定）
  2. 逐页渲染成 203dpi 位图（PDF 多页 = 多条数据，天然支持批量）
  3. 通过 USB 队列发送到汉印 M1
  4. 把已打印文件移入 printed/ 子目录

用法:
  python watch-and-print.py                 # 默认监听 D:\\newdesktop
  python watch-and-print.py --dir "D:\\labels"
"""
import sys, os, time, shutil, argparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding="utf-8") if sys.stdout else None

import hprt_core as core

EXTS = (".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".webp")


def log(msg: str):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    f = globals().get("_LOGF")
    if f:
        f.write(line + "\n")
        f.flush()
    else:
        print(line, file=sys.stdout if sys.stdout else sys.stderr, flush=True)


def wait_stable(path: str, settle=1.5, timeout=20.0) -> bool:
    """等文件大小稳定（避免读到还在写入的文件）"""
    last = -1
    stable_since = None
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            size = os.path.getsize(path)
        except OSError:
            return False
        if size == last and size > 0:
            if stable_since is None:
                stable_since = time.time()
            elif time.time() - stable_since >= settle:
                return True
        else:
            stable_since = None
            last = size
        time.sleep(0.3)
    return False


def render_pages(path: str):
    """返回该文件的每页位图 raster 列表（PDF 多页 -> 多张标签）"""
    low = path.lower()
    if not low.endswith(".pdf"):
        return [core.image_to_raster(path, fit="cover")]

    import pymupdf
    from PIL import Image

    out = []
    doc = pymupdf.open(path)
    for i in range(doc.page_count):
        page = doc.load_page(i)
        pix = page.get_pixmap(dpi=203)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("L")
        # 尺寸对齐 320x480
        canvas = Image.new("L", (core.IMG_W, core.IMG_H), 255)
        canvas.paste(img.resize((core.IMG_W, core.IMG_H), Image.LANCZOS), (0, 0))
        bw = canvas.convert("1", dither=Image.Dither.NONE)
        out.append(bytes(b ^ 0xFF for b in bw.tobytes()))
    doc.close()
    return out


def print_file(path: str) -> bool:
    try:
        pages = render_pages(path)
        for i, raster in enumerate(pages):
            payload = core.build_frame(raster)
            core.usb_print(payload)
            log(f"  → 第 {i + 1}/{len(pages)} 页已发送 ({len(payload)}B)")
        return True
    except Exception as e:
        log(f"  ✗ 打印失败: {type(e).__name__}: {e}")
        return False


def main():
    ap = argparse.ArgumentParser()
    default_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "labels")
    ap.add_argument("--dir", default=os.path.abspath(default_dir), help="监听目录（默认项目内 labels/，专用于标签）")
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--once", action="store_true", help="只扫描启动后新增的文件（调试用）")
    ap.add_argument("--log", default=None, help="日志文件（pythonw 后台运行时用）")
    args = ap.parse_args()

    if args.log:
        logf = open(args.log, "a", encoding="utf-8", buffering=1)
        globals()["_LOGF"] = logf
        log(f"===== watcher start {time.strftime('%Y-%m-%d %H:%M:%S')} =====")

    watch = args.dir
    done_dir = os.path.join(watch, "printed")
    os.makedirs(done_dir, exist_ok=True)
    log(f"监听目录: {watch}")
    log(f"已打印文件移到: {done_dir}")

    # 安全基线：启动时目录里已有的文件一律视为历史文件，绝不打印
    baseline = {
        os.path.join(watch, n) for n in os.listdir(watch)
        if n.lower().endswith(EXTS) and os.path.isfile(os.path.join(watch, n))
    }
    if baseline:
        log(f"忽略启动前已存在的 {len(baseline)} 个文件（只打印之后新放入的）")
    log("把 PDF/PNG 放进该目录即自动打印（Ctrl-C 退出）")

    seen = set(baseline)
    while True:
        try:
            for name in sorted(os.listdir(watch)):
                if not name.lower().endswith(EXTS):
                    continue
                full = os.path.join(watch, name)
                if not os.path.isfile(full) or full in seen:
                    continue
                # 跳过子目录里的文件
                if os.path.dirname(os.path.abspath(full)) != os.path.abspath(watch):
                    continue
                seen.add(full)
                if not wait_stable(full):
                    log(f"跳过（文件未稳定）: {name}")
                    continue
                log(f"发现: {name}")
                if print_file(full):
                    try:
                        shutil.move(full, os.path.join(done_dir, f"{int(time.time())}_{name}"))
                        log(f"  已归档")
                    except Exception as e:
                        log(f"  归档失败: {e}")
                else:
                    seen.discard(full)
        except Exception as e:
            log(f"扫描出错: {type(e).__name__}: {e}")

        if args.once:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
