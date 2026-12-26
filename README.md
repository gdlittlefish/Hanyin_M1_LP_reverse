# Hanyin M1 (HPRT M1-f15e) 标签打印机协议逆向

> 完整逆向汉印 **HPRT M1** 便携热敏标签打印机的私有打印协议（BLE + USB 双通道），
> 并提供可直接运行的 Python 实现：图片/照片打印、文字标签、TCP 9100 打印网关、MCP server。
> **无需官方 App、无需驱动**。

---

## 亮点

- 📡 **BLE 与 USB 双通道**：BLE 走私有 GATT 通道（`FF00` 服务）；USB 是标准 USB 打印类（Class 7），走 Windows spooler RAW，**无需握手和加密**
- 🖨️ **任意位图打印**：固件无字库，一切内容以 1bpp 位图 + LZO1X 压缩发送（320×480 = 40×60mm @203dpi）
- 🌐 **TCP 9100 网关**：把 ZPL 文本指令/光栅翻译成 M1 协议，任何能打 Zebra 标签的软件都能用
- 🤖 **MCP server**：AI Agent 可直接调用（打印图片、文字标签、ZPL、预览、状态）
- 📸 **照片打印**：Floyd–Steinberg 抖动 + 自动对比度，19KB 大文件也稳（流控 ACK）
- 🧪 **完整复现路径**：抓包证据、探测脚本、极性实验、保活实验

## 设备信息

| 项 | 值 |
|---|---|
| 型号 | 汉印 HPRT M1（蓝牙名 `M1-f15e`，固件 `1.01.13V4111`） |
| 分辨率 | 203 dpi（8 dots/mm） |
| 标签 | 40 × 60 mm（320 × 480 dots） |
| 蓝牙 | BLE：服务 `FF00` / 写 `FF02` / 通知 `FF01`+`FF03` |
| USB | USB 打印类（Class 7），`VID_2AAF & PID_4034` |
| 指令集 | 私有 ESC/POS 风格光栅 + LZO1X-1 压缩（**不是 TSPL/CPCL**） |

详细协议规范见 **[docs/protocol.md](docs/protocol.md)**；原始抓包见 **[docs/captures/logcat-commands.txt](docs/captures/logcat-commands.txt)**。

---

## 协议速览（TL;DR）

```
传输   BLE: 0000FF00  写=FF02  回(OK)=FF01  状态/ACK=FF03
       USB: Windows 打印队列 RAW（USB 打印类，自动分配 USB001）

握手   1B 1C 73 65 74 20 6D 6D <n> <m>     ESC GS "set mm" n m   (n,m ∈ 1..100)
       FF01 回 "OK"(4F 4B) → 之后所有字节 XOR (n+m)&0xFF
       （实测可跳过握手直接发明文）

打印   1B 61 02
         N × [ 1D 76 30 30  xL xH  yL yH  clen(LE32)  LZO1X-1(40B/行 × 25行) ]
       1D 66 C0 03

光栅   320×480，1bpp，MSB 在左；bit 1 = 加热（黑），bit 0 = 白
压缩   LZO1X-1 裸流；python-lzo 的 compress() 需切掉前 5 字节私有头
流控   BLE 每包 FF03 回 01 01；大文件必须等 ACK 再发下一包
```

---

## 仓库结构

```
Hanyin_M1_LP_reverse/
├── README.md
├── LICENSE
├── docs/
│   ├── protocol.md                    # 协议规范
│   └── captures/logcat-commands.txt   # 真机完整指令序列（带注释）
└── scripts/
    ├── hprt_core.py                   # 核心库：位图/文字 → 光栅 → 协议帧；USB 打印
    ├── usb_raw.py                     # Windows 打印队列 RAW 直发（ctypes winspool）
    ├── real-print.py                  # BLE 最小打印示例（握手 + XOR + LZO 条带）
    ├── print-photo.py                 # 照片打印（抖动，默认 USB）
    ├── print-intro.py                 # 文字标签（衬线标题 + 宋体正文）
    ├── hprt_gateway.py                # TCP 9100 网关（ZPL/ESC-POS → M1）
    ├── zpl_render.py                  # ZPL 文本指令本地渲染器
    ├── mcp_server.py                  # MCP server（5 个工具）
    ├── watch-and-print.py             # 文件夹监听自动打印（可选）
    └── ... 探测/实验脚本（见下）
```

### 脚本清单

| 脚本 | 说明 |
|---|---|
| `hprt_core.py` | 核心库：`image_to_raster` / `text_label_to_raster` / `build_frame` / `usb_print` |
| `usb_raw.py` | Windows spooler RAW 发送（ctypes 调 winspool） |
| `real-print.py` | BLE 完整打印示例（握手 → XOR → 光栅条带） |
| `print-photo.py` | 照片打印：抖动/提亮/旋转/裁剪；默认 USB，`--ble` 切蓝牙 |
| `print-intro.py` | 文字标签打印（4× 超采样 → 阈值） |
| `hprt_gateway.py` | TCP 9100 网关；`--output usb|ble`、`--usb-printer`、`--port`、`--mac` |
| `zpl_render.py` | ZPL 文本指令渲染（^FO/^A0/^FD/^FB/^BC/^BQ/^GB/^GF，支持中文） |
| `mcp_server.py` | MCP server：`print_image` `print_text_label` `print_zpl` `render_preview` `printer_status` |
| `watch-and-print.py` | 监听目录，出现 PDF/PNG 自动打印（多页 PDF = 多张标签） |
| `probe.py` / `probe-com4.ps1` | 早期串口/指令探测（COM4 为无效通道的验证） |
| `ble-probe.py` / `ble-print-test.py` / `ble-write-variants.py` / `enum-ble-services.ps1` | BLE GATT 枚举与写入实验 |
| `handshake-print.py` / `handshake-cpcl.py` | 握手 + XOR 加密验证 |
| `keepalive-probe.py` / `link-diag.py` | BLE 保活（心跳）实验 |
| `polarity-probe.py` | 位极性裁定（FF / 00 / AA 三条带） |
| `parse-btsnoop.py` | btsnoop 日志解析器（ATT 层） |
| `dump-dart-strings.py` / `strings-search.py` | Dart 快照/二进制字符串提取 |
| `test-gateway.py` / `spooler-raw-test.ps1` | 网关与打印队列测试 |

---

## 快速开始

### 依赖

```bash
pip install pillow python-lzo bleak
# 可选（按需）
pip install pymupdf python-barcode qrcode mcp
```

### 1) USB 直连（推荐，稳定无休眠问题）

先给设备建一个 RAW 打印队列（Windows 自动把 M1 分配为 `USB001`）：

```powershell
Add-PrinterDriver -Name "Generic / Text Only"
Add-Printer -Name "HPRT M1 USB" -DriverName "Generic / Text Only" -PortName "USB001"
```

打印任意图片：

```python
import sys; sys.path.insert(0, "scripts")
from hprt_core import image_to_raster, build_frame, usb_print

raster = image_to_raster("photo.jpg", rotate=90, brightness=1.35, fit="cover")
usb_print(build_frame(raster))
```

或直接用脚本：

```bash
python scripts/print-photo.py "photo.jpg" --rotate 90 --brightness 1.35
python scripts/print-photo.py "label.pdf"          # PDF 直接打（203dpi 栅格化）
```

### 2) BLE 直连（无需 USB）

```bash
python scripts/real-print.py --variant 1            # 打印内置测试标签
```

> 默认 MAC 是测试机地址，请改成你的设备（多数脚本顶部有 `MAC = ...`）。

### 3) TCP 9100 网关（给第三方标签软件用）

```bash
python scripts/hprt_gateway.py --output usb
```

在任何能输出 ZPL 的标签设计软件里把打印机设为 **TCP/IP `127.0.0.1:9100`**（不要选 Windows 队列）。
网关会把 ZPL 指令渲染成位图再发给 M1。英文/条码/二维码/ZPL 光栅都支持；中文由本地渲染器绘制。
> 也支持 ESC/POS 光栅流（`1D 76 30` 开头）直接透传。

### 4) MCP server（AI Agent 调用）

```json
{
  "mcpServers": {
    "hprt": {
      "command": "python",
      "args": ["E:/path/to/Hanyin_M1_LP_reverse/scripts/mcp_server.py"]
    }
  }
}
```

工具：`print_image`、`print_text_label`、`print_zpl`、`render_preview`、`printer_status`。

---

## 逆向方法（复现路径）

1. **静态分析**：`jadx` 反编译汉码 App（`com.hprt.hmark.toc`）→ `HPRTAndroidSDK`
   （`BTOperator`：握手/XOR/连接；`Check.ChackHands`：`set mm` 握手；`HPRTPrinterHelper`：指令拼接）
2. **动态抓包**：手机开 `adb logcat`，App 内嵌 SDK 会把每条发出的指令明文打成十六进制
   （`Log.d("PrintHMark", "指令:" + hex)`）——一次性拿到完整指令流（见 `docs/captures/`）
3. **逐项验证**：
   - `ble-probe.py` 枚举 GATT（FF00/FF02/FF01/FF03）
   - `handshake-print.py` 验证 `set mm` 握手 + XOR 密钥
   - `polarity-probe.py` 用 FF / 00 / AA 三条带确定 bit 极性
   - `print-photo.py` 大文件流控（FF03 ACK）验证

---

## 已知限制 / 注意事项

- **深度休眠**：空闲约 30 秒后固件休眠（BLE 停止广播、USB 可能掉枚举）。按一下电源键唤醒即可（USB 重新枚举后队列任务继续）。
- **频繁连接/断开** 可能让固件停止广播 → 断电重启恢复。
- **BLE 大文件** 必须做逐包 ACK 流控，否则丢包卡纸。
- **无 TSPL/CPCL**：固件只认位图协议；文本必须先渲染成位图。
- **手机 App 会抢占连接**：BLE 测试前关闭手机蓝牙或强杀汉码 App。
- 不同固件版本（本机 `1.01.13V4111`）细节可能有差异，请以实测为准。

---

## 免责声明

本项目仅用于**学习、研究与个人使用**，与汉印（HPRT）官方无关。协议通过公开的 App 与设备通信行为分析得到；
"HPRT"、"汉印" 等商标归其权利人所有。请勿用于非法用途，并遵守当地法律法规。

## License

[MIT](LICENSE)
