# -*- coding: utf-8 -*-
"""HPRT M1 打印网关
监听 TCP 9100 (JetDirect)，接收打印数据：
  - ZPL (^XA...^XZ)：解析 ^GF 光栅/^PW/^LL/^PQ，合成位图后转 M1 LZO 光栅
  - ESC/POS（1D 76 30 开头）：原始字节直接透传（已是打印机语言）

输出通道（--output）：
  usb（默认，推荐）: 经 Windows 打印队列 "HPRT M1 USB"(USB001) RAW 直发
                     —— 无需握手/加密，无休眠、无广播、无需保活
  ble:              BLE 直连（FF00/FF02），需心跳保活 + 逐包 ACK 流控

Windows 侧：
  第三方软件 → ZDesigner ZD421-203dpi ZPL 队列 (IP 127.0.0.1:9100)
             → 本网关（ZPL→M1 翻译）
             → HPRT M1 USB 队列 (USB001, RAW)
             → 打印机
"""
import sys, os, time, argparse, asyncio, re

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# pythonw.exe（无控制台）下 sys.stdout 为 None，重定向日志前不能调用 reconfigure
if sys.stdout is not None:
    sys.stdout.reconfigure(encoding="utf-8")

DEFAULT_MAC = "06:13:6B:51:F1:5E"
STRIP_ROWS = 25
M1_ROW_BYTES = 40  # M1 打印头 320 点

SVC_UUID = "0000ff00-0000-1000-8000-00805f9b34fb"
CHR_WRITE = "0000ff02-0000-1000-8000-00805f9b34fb"

# ---------- BLE 长连接（保活） ----------
CHR_NOTIFY = "0000ff01-0000-1000-8000-00805f9b34fb"
CHR_STATUS = "0000ff03-0000-1000-8000-00805f9b34fb"

HB_INTERVAL = 20                      # 心跳间隔（秒），远小于固件 ~30s 深度休眠阈值
HB_CMD = bytes([0x1B, 0x12, 0x64])    # ESC DC1 'd' 状态查询（不出纸）
DEFAULT_USB_PRINTER = "HPRT M1 USB"   # 绑 USB001 (VID_2AAF&PID_4034) 的 RAW 队列


def build_frame(raster: bytes, row_bytes: int) -> bytes:
    """1bpp 光栅（0=黑）→ M1 私有协议帧：1B 61 02 + N×[GS v 0 30 + LZO] + 1D 66 C0 03"""
    import lzo
    rows = len(raster) // row_bytes
    frame = bytearray([0x1B, 0x61, 0x02])
    off = 0
    while off < rows:
        h = min(STRIP_ROWS, rows - off)
        chunk = raster[off * row_bytes : (off + h) * row_bytes]
        comp = lzo.compress(chunk, 1)[5:]
        frame += bytes([0x1D, 0x76, 0x30, 0x30])
        frame += bytes([row_bytes & 0xFF, (row_bytes >> 8) & 0xFF, h & 0xFF, (h >> 8) & 0xFF])
        frame += len(comp).to_bytes(4, "little")
        frame += comp
        off += h
    frame += bytes([0x1D, 0x66, 0xC0, 0x03])
    return bytes(frame)


class UsbOutput:
    """USB 打印机输出：经 Windows 打印队列 RAW 直发（无休眠、无广播、最快）"""

    def __init__(self, printer_name: str = DEFAULT_USB_PRINTER):
        self.printer_name = printer_name

    async def start(self):
        pass

    async def close(self):
        pass

    async def ensure_ready(self) -> None:
        pass

    async def send_frames(self, raster: bytes, row_bytes: int, copies: int) -> None:
        from usb_raw import raw_print
        frame = build_frame(raster, row_bytes)
        for c in range(copies):
            await asyncio.to_thread(raw_print, self.printer_name, frame)
            if copies > 1:
                await asyncio.sleep(0.5)
        print(f"  [usb] sent {copies} copy(ies), frame {len(frame)} bytes -> {self.printer_name}")

    async def send_raw(self, data: bytes) -> None:
        from usb_raw import raw_print
        await asyncio.to_thread(raw_print, self.printer_name, data)
        print(f"  [usb] passthrough {len(data)} bytes -> {self.printer_name}")


class HprtLink:
    """打印机的持久 BLE 连接：心跳保活 + 断线自愈 + 打印/心跳互斥。

    背景：M1 空闲后自动断开并深度休眠（停止广播）。保持 GATT 连接 + 周期发送
    状态查询可避免休眠；一旦断开，下一次需要时自动重连（带唤醒窗口重试）。
    """

    def __init__(self, mac: str, hb_interval: int = HB_INTERVAL):
        self.mac = mac
        self.hb_interval = hb_interval
        self.client = None
        self.acks = 0
        self.io_lock = asyncio.Lock()   # 打印期间独占，心跳让路
        self._stop = asyncio.Event()
        self._hb_task = None
        self.connected_since = None
        self.hb_sent = 0
        self.reconnects = 0

    @property
    def is_connected(self) -> bool:
        return self.client is not None and self.client.is_connected

    # ---- 连接管理 ----
    @staticmethod
    def _service_ready(client) -> bool:
        """校验 GATT 服务表完整（Windows BLE 栈偶发返回不完整缓存，需重连）"""
        try:
            for s in client.services:
                if str(s.uuid).lower() == SVC_UUID:
                    return any(str(c.uuid).lower() == CHR_WRITE for c in s.characteristics)
            return False
        except Exception:
            return False

    async def connect(self, attempts: int = 4) -> bool:
        import bleak
        for i in range(attempts):
            if self._stop.is_set():
                return False
            dev = await bleak.BleakScanner.find_device_by_address(self.mac, timeout=8.0)
            if dev:
                client = None
                try:
                    client = bleak.BleakClient(dev, timeout=15)
                    await client.connect()
                    await asyncio.sleep(0.6)      # 给固件准备服务表的时间
                    if not self._service_ready(client):
                        print("  [link] GATT services incomplete, reconnecting...")
                        try:
                            await client.disconnect()
                        except Exception:
                            pass
                        await asyncio.sleep(1.0)
                        continue
                    # 订阅可能偶发失败（服务发现抖动），非致命
                    try:
                        await client.start_notify(CHR_NOTIFY, lambda h, d: None)
                    except Exception:
                        pass
                    try:
                        await client.start_notify(CHR_STATUS, self._on_status)
                    except Exception:
                        pass
                    await asyncio.sleep(0.3)
                    self.client = client
                    self.connected_since = time.time()
                    print(f"  [link] connected to {dev.name}")
                    return True
                except Exception as e:
                    print(f"  [link] connect failed: {type(e).__name__}: {e}")
                    if client:
                        try:
                            await client.disconnect()
                        except Exception:
                            pass
            else:
                print(f"  [link] not advertising (attempt {i + 1}/{attempts}), retrying...")
            await asyncio.sleep(2)
        return False

    def _on_status(self, _h, d):
        v = bytes(d)
        if v == b"\x01\x01":
            self.acks += 1

    async def ensure_connected(self) -> None:
        """打印前调用：没有活连接就建立（含唤醒重试）"""
        if self.is_connected:
            return
        self.reconnects += 1
        if not await self.connect():
            raise RuntimeError(f"BLE device {self.mac} not reachable (printer asleep or occupied?)")

    async def close(self):
        self._stop.set()
        if self._hb_task:
            self._hb_task.cancel()
        if self.client:
            try:
                await self.client.disconnect()
            except Exception:
                pass
        self.client = None

    # ---- 心跳 ----
    def start_heartbeat(self):
        if self._hb_task is None or self._hb_task.done():
            self._hb_task = asyncio.create_task(self._hb_loop())

    async def _hb_loop(self):
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.hb_interval)
                return  # 收到停止信号
            except asyncio.TimeoutError:
                pass
            if self._stop.is_set():
                return

            # 未连接：后台自动重连
            if not self.is_connected:
                print("[hb] link down, reconnecting...")
                async with self.io_lock:
                    if not self.is_connected:
                        await self.connect(attempts=1)
                continue

            # 打印进行中：让路（打印本身即流量）
            if self.io_lock.locked():
                continue

            async with self.io_lock:
                try:
                    await self.client.write_gatt_char(CHR_WRITE, HB_CMD, response=True)
                    self.hb_sent += 1
                    print(f"[hb] #{self.hb_sent} ok (acks={self.acks})")
                except Exception as e:
                    print(f"[hb] failed: {type(e).__name__}: {e} — dropping link")
                    try:
                        await self.client.disconnect()
                    except Exception:
                        pass
                    self.client = None

    # ---- 带流控的数据写入 ----
    async def write_flow(self, data: bytes, chunk_size: int = 180) -> None:
        """发第 idx 个包前等前 idx 个包的 FF03 01 01 ACK 到位（防缓冲溢出丢包）"""
        if not self.is_connected:
            await self.ensure_connected()
        base = self.acks
        chunks = [data[i:i + chunk_size] for i in range(0, len(data), chunk_size)]
        for idx, chunk in enumerate(chunks):
            expected = base + idx
            waited = 0.0
            while self.acks < expected and waited < 3.0:
                await asyncio.sleep(0.01)
                waited += 0.01
            await self.client.write_gatt_char(CHR_WRITE, chunk, response=True)
        # 排空：等剩余 ACK
        expected_total = base + len(chunks)
        deadline = asyncio.get_event_loop().time() + 40
        while self.acks < expected_total and asyncio.get_event_loop().time() < deadline:
            await asyncio.sleep(0.1)

    # ---- 高层打印 ----
    async def send_frames(self, raster: bytes, row_bytes: int, copies: int) -> None:
        """把 1bpp 光栅（0=黑）按 M1 协议打包发送"""
        frame = build_frame(raster, row_bytes)
        async with self.io_lock:          # 打印独占，心跳让路
            await self.ensure_connected()
            for c in range(copies):
                await self.write_flow(frame)
                if copies > 1:
                    await asyncio.sleep(0.8)
        print(f"  [ble] sent {copies} copy(ies), frame {len(frame)} bytes")

    async def send_raw(self, data: bytes) -> None:
        """ESC/POS 原始流直接透传"""
        async with self.io_lock:
            await self.ensure_connected()
            await self.write_flow(data)
        print(f"  [ble] passthrough {len(data)} bytes")

# ---------- ZPL 解析 ----------
def decode_zpl(data: bytes) -> str:
    """ZPL 解码：^CI28 = UTF-8；否则 UTF-8 优先，失败回退 latin-1"""
    if b"^CI28" in data:
        return data.decode("utf-8", errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1", errors="replace")


def has_cjk(text: str) -> bool:
    """是否含中日韩字符（ZPL 内置 ^A0 字体不含这些字形，真实引擎会丢字）"""
    return any(ord(c) > 0x2E7F for c in text)


def render_via_labelary(data: bytes, width_mm: float = 40.0, height_mm: float = 60.0,
                        dpmm: int = 8, timeout: float = 20.0):
    """用 Labelary（真实 ZPL 渲染引擎）把 ZPL 渲成位图

    返回 (raster, row_bytes, copies) 或 None。dpmm=8 即 203dpi，与 M1 一致。
    """
    import urllib.request
    import io

    w_in, h_in = width_mm / 25.4, height_mm / 25.4
    url = f"http://api.labelary.com/v1/printers/{dpmm}dpmm/labels/{w_in:.4f}x{h_in:.4f}/0/"
    req = urllib.request.Request(
        url, data=data,
        headers={"Accept": "image/png", "Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        png = resp.read()

    from PIL import Image
    img = Image.open(io.BytesIO(png)).convert("L")
    # 对齐到 M1 光栅尺寸（Labelary 可能差 1px）
    canvas = Image.new("L", (M1_ROW_BYTES * 8, 480), 255)
    canvas.paste(img, (0, 0))
    bw = canvas.point(lambda v: 0 if v < 128 else 255, mode="L").convert("1")
    return bytes(b ^ 0xFF for b in bw.tobytes()), M1_ROW_BYTES, 1


def parse_zpl_to_rasters(data: bytes, default_pw=320, default_ll=480):
    """ZPL -> label 位图列表 (raster, row_bytes, copies)。

    两条路径：
      - 含 ^GF 光栅：按光栅块解析（Windows 驱动渲染后的输出）
      - 文本指令：本地 zpl_render 用系统字体渲染（支持中文）

    可选：设置环境变量 HPRT_ZPL_LABELARY=1 且 ZPL 不含中文时，改用 Labelary
    真实 ZPL 引擎渲染（排版与真机 100% 一致，但需联网且内容会上传）。
    """
    text = decode_zpl(data)

    if "^GF" in text.upper():
        return _parse_gf_rasters(data, text, default_pw, default_ll)

    if os.environ.get("HPRT_ZPL_LABELARY") == "1" and not has_cjk(text):
        try:
            result = render_via_labelary(data)
            if result:
                print(f"  [zpl] rendered via Labelary (8dpmm) -> {len(result[0])} bytes")
                return [result]
        except Exception as e:
            print(f"  [zpl] Labelary unavailable ({type(e).__name__}: {e}), using local renderer")

    try:
        import zpl_render
        raster, pw, ll, copies = zpl_render.render(text, default_pw, default_ll)
        print(f"  [zpl] rendered locally -> {pw}x{ll}, {copies} copy(ies)")
        return [(raster, (pw + 7) // 8, copies)]
    except Exception as e:
        print(f"  [zpl] local render failed: {type(e).__name__}: {e}")
        return []


def _parse_gf_rasters(data: bytes, text: str, pw=320, ll=480):
    """解析含 ^GF 的 ZPL（驱动预渲染的光栅路径）"""
    from PIL import Image
    pw, ll = default_pw, default_ll
    m = re.search(r"\^PW(\d+)", text)
    if m: pw = max(8, int(m.group(1)))
    m = re.search(r"\^LL(\d+)", text)
    if m: ll = max(8, int(m.group(1)))
    m = re.search(r"\^PQ(\d+)", text)
    copies = max(1, int(m.group(1))) if m else 1

    # 位约定（极性探针实测）：bit 1 = 加热(黑)。白底 = 像素 0；ZPL 黑点(位1) = 像素 255
    img = Image.new("1", (pw, ll), 0)
    px = img.load()

    fo_x = fo_y = 0
    i = 0
    n = len(text)
    simple = re.compile(r"\^(?:XA|XZ|CI\d+|MD[+-]?\d+|MT[A-Z]|LH\d+,\d+|LT\d+|MNY|MM[A-Z]|PQ\d+|PR\d+|FW[A-Z])")
    gf = re.compile(r"\^GF([ABC])?,(\d+),(\d+),(\d+),?")

    while i < n:
        if text[i] != "^":
            i += 1
            continue
        m2 = re.match(r"\^FO(-?\d+),(-?\d+)", text[i:])
        if m2:
            fo_x, fo_y = int(m2.group(1)), int(m2.group(2))
            i += m2.end()
            continue
        m2 = gf.match(text[i:])
        if m2:
            comp, ttl, bpl, rows = (m2.group(1) or "A"), int(m2.group(2)), int(m2.group(3)), int(m2.group(4))
            j = i + m2.end()
            if comp == "A":
                hexchars = []
                while j < n and len(hexchars) < ttl * 2:
                    ch = text[j]
                    if ch in "0123456789ABCDEFabcdef":
                        hexchars.append(ch)
                    j += 1
                raw = bytes.fromhex("".join(hexchars))
            elif comp == "B":
                raw = bytes(data[j:j+ttl]); j += ttl
            else:
                print("  [zpl] ^GF type C (compressed) not supported, skipped")
                i = j
                continue
            # 画黑点：ZPL bit1 = 黑 → 像素 255（打包为 bit1 = 加热）
            for r in range(rows):
                yy = fo_y + r
                if yy >= ll: break
                base = r * bpl
                for cb in range(bpl):
                    byte = raw[base + cb] if base + cb < len(raw) else 0
                    if byte == 0:
                        continue
                    xx0 = fo_x + cb * 8
                    for bit in range(8):
                        if byte & (0x80 >> bit):
                            xx = xx0 + bit
                            if xx < pw:
                                px[xx, yy] = 255
            i = j
            continue
        m2 = simple.match(text[i:])
        if m2:
            i += m2.end()
            continue
        nxt = text.find("^", i + 1)
        i = nxt if nxt != -1 else n

    raster = bytes(img.tobytes())  # mode '1' tobytes：1=白(不加热) 0=黑(加热) ✓
    return [(raster, (pw + 7) // 8, copies)]

# ---------- 任务处理 ----------
async def handle_job(data: bytes, output):
    if len(data) < 8:
        print("  [job] too small, ignored"); return
    # 存档最近一次作业原文，便于排查（覆盖写，不占空间）
    try:
        dump = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "analysis", "last-job.bin")
        with open(os.path.abspath(dump), "wb") as f:
            f.write(data)
    except Exception:
        pass
    if b"^XA" in data[:128] or b"^GFA" in data or b"^FO" in data[:64]:
        print(f"  [job] ZPL detected ({len(data)} bytes)")
        for raster, row_bytes, copies in parse_zpl_to_rasters(data):
            # 宽度适配 M1 320 点：裁剪或居中补白
            if row_bytes != M1_ROW_BYTES:
                rows = len(raster) // row_bytes
                fixed = bytearray()
                if row_bytes > M1_ROW_BYTES:
                    cut = (row_bytes - M1_ROW_BYTES) // 2
                    for r in range(rows):
                        fixed += raster[r*row_bytes+cut : r*row_bytes+cut+M1_ROW_BYTES]
                else:
                    pad = M1_ROW_BYTES - row_bytes
                    left, right = pad // 2, pad - pad // 2
                    for r in range(rows):
                        fixed += b"\x00"*left + raster[r*row_bytes:(r+1)*row_bytes] + b"\x00"*right
                raster, row_bytes = bytes(fixed), M1_ROW_BYTES
            await output.send_frames(raster, row_bytes, copies)
    elif data[:3] == b"\x1d\x76\x30":
        print(f"  [job] ESC/POS raster passthrough ({len(data)} bytes)")
        await output.send_raw(data)
    else:
        print(f"  [job] unknown format ({len(data)} bytes), head: {data[:24].hex()}")

# ---------- TCP 服务器 ----------
async def client_loop(reader, writer, output, jobs_sem):
    addr = writer.get_extra_info("peername")
    buf = bytearray()
    try:
        while True:
            chunk = await asyncio.wait_for(reader.read(65536), timeout=8.0)
            if not chunk:
                break
            buf.extend(chunk)
    except asyncio.TimeoutError:
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass
    if buf:
        print(f"[conn] {addr} -> {len(buf)} bytes")
        async with jobs_sem:
            try:
                await handle_job(bytes(buf), output)
            except Exception as e:
                print(f"  [job] ERROR: {e}")
        print("[conn] done")

async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9100)
    ap.add_argument("--output", choices=["usb", "ble"], default="usb",
                    help="输出通道：usb=Windows 队列 RAW 直发（推荐，无休眠）, ble=蓝牙")
    ap.add_argument("--usb-printer", default=DEFAULT_USB_PRINTER)
    ap.add_argument("--mac", default=DEFAULT_MAC)
    ap.add_argument("--hb-interval", type=int, default=HB_INTERVAL, help="BLE 心跳间隔秒（0=关闭）")
    ap.add_argument("--log", default=None, help="日志文件路径（后台/计划任务运行时用）")
    args = ap.parse_args()

    if args.log:
        logf = open(args.log, "a", encoding="utf-8", buffering=1)
        sys.stdout = logf
        sys.stderr = logf
        print(f"\n===== gateway start {time.strftime('%Y-%m-%d %H:%M:%S')} =====")

    if args.output == "usb":
        output = UsbOutput(args.usb_printer)
        print(f"Output: USB RAW via print queue {args.usb_printer!r}")
        print("        (no BLE, no sleep, no keep-alive needed)")
    else:
        output = HprtLink(args.mac, hb_interval=args.hb_interval)
        if args.hb_interval > 0:
            asyncio.create_task(output.connect(attempts=1))
            output.start_heartbeat()
            print(f"Keep-alive enabled: heartbeat every {args.hb_interval}s")
        else:
            print("Keep-alive disabled (connect on demand)")

    await output.start()

    jobs_sem = asyncio.Semaphore(1)
    server = await asyncio.start_server(
        lambda r, w: client_loop(r, w, output, jobs_sem), "0.0.0.0", args.port)
    print(f"HPRT gateway listening on 0.0.0.0:{args.port}")
    print("Waiting for print jobs... (Ctrl-C to stop)")
    try:
        async with server:
            await server.serve_forever()
    finally:
        await output.close()

if __name__ == "__main__":
    asyncio.run(main())
