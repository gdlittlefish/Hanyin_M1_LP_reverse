# HPRT M1 (M1-f15e) 打印协议规范

> 适用设备：汉印 HPRT M1 便携热敏标签打印机（蓝牙名 `M1-f15e`，固件 `1.01.13V4111`）
> 本文档基于实机抓包与静态逆向整理（2026-11），每条都经真机验证。

---

## 1. 设备信息

| 项 | 值 |
|---|---|
| 型号 | HPRT M1（消费级便携标签机） |
| 分辨率 | 203 dpi（8 dots/mm） |
| 打印头宽度 | 320 dots（40mm） |
| 标签纸 | 40 × 60 mm（320 × 480 dots），GAP 间隙纸 |
| 蓝牙 | BLE，广播名 `M1-xxxx`（MAC 末 4 位 hex） |
| USB | 标准 **USB 打印类**（Class 7），`VID_2AAF & PID_4034` |
| 指令体系 | 私有 ESC/POS 风格光栅指令 + LZO1X 压缩（**不是 TSPL/CPCL**） |
| 字库 | 无（固件不内置字体，所有内容必须是位图） |

---

## 2. 传输层

### 2.1 BLE GATT

| 用途 | UUID |
|---|---|
| 服务 | `0000FF00-0000-1000-8000-00805F9B34FB` |
| 写（命令通道） | `0000FF02-0000-1000-8000-00805F9B34FB`（write / write-without-response） |
| 通知（数据通道） | `0000FF01-0000-1000-8000-00805F9B34FB`（握手应答 `"OK"`=4F 4B / `"NG"`=4E 47） |
| 通知（状态通道） | `0000FF03-0000-1000-8000-00805F9B34FB`（连接后上报 `01 04`、`02 AA 00`；每收一包回 `01 01` ACK） |

> HPRT 设备的广播包通常不含 FF00 服务 UUID —— Web Bluetooth 里若用服务过滤会列表为空，要 `acceptAllDevices: true`。

### 2.2 握手与加密（可选）

```
明文发送 10 字节:  1B 1C 73 65 74 20 6D 6D <n> <m>
                   ESC GS  "  s  e  t     m  m"  n  m
```
- `n`, `m` ∈ 1..100 随机数（App 用随机值）
- 成功：FF01 回 `4F 4B` (`OK`)
- 之后**所有发送数据逐字节 XOR `(n + m) & 0xFF`**
- 失败（无响应 / `NG`）：按 SDK 逻辑继续明文通信
- **实测：完全不握手直接发明文数据也能打印**，加密是可选的

### 2.3 USB 通道（推荐）

- 设备为 USB 打印机类，Windows 自动加载 `usbprint.sys` 并分配 `USB00x` 端口
- 通过 Windows 打印 spooler 以 **RAW** 方式直发协议字节即可
- **无需握手、无需加密、无流控限制**，比 BLE 稳定且快
- 参考 `scripts/usb_raw.py`

---

## 3. 打印数据格式

一次打印作业（明文状态）：

```
1B 61 02                          ; ESC a 02 — 开始光栅
  ┌ 条带 1
  │ 1D 76 30 30  xL xH yL yH  clen(LE32)  <LZO1X-1 数据>
  ├ 条带 2
  │ ...
  └ 条带 N
1D 66 C0 03                       ; GS f C0 03 — 走纸到下一张标签
```

### 3.1 光栅条带（GS v 0 '0'）

| 字段 | 长度 | 说明 |
|---|---|---|
| `1D 76 30 30` | 4 | GS v 0 `'0'` |
| `xL xH` | 2 | 每行字节数（LE16）= `0x0028` = 40 字节 = **320 dots** |
| `yL yH` | 2 | 本带行数（LE16）= `0x0019` = **25 行** |
| `clen` | 4 | 压缩数据长度（LE32） |
| 数据 | `clen` | 单带位图（`x` 字节/行 × `y` 行）的 LZO1X-1 压缩流 |

- 40×60mm 标签共 480 行 → 20 条带：19 × 25 行 + 1 × 5 行
- 条带行数可以自定义（本实现固定 25 行/带）

### 3.2 位图格式

- **1bpp**，每字节高位在左（bit7 = 行内最左点）
- **bit 1 = 加热（黑），bit 0 = 白** ← 实测裁定（极性探针 FF/00/AA）
- 宽 320 dots × 高 480 dots

### 3.3 LZO 压缩

- 裸 **LZO1X-1** 流（以 `11 00 00` 结尾标记结束）
- Python `python-lzo`：`lzo.compress(data, 1)` 输出前有 5 字节私有头
  （`0xF0` + 4 字节大端原长度），需切掉：`lzo.compress(data,1)[5:]`
- 解压校验：`lzo.decompress(comp, False, len(chunk))`

### 3.4 流控 ACK（大文件必读）

FF03 每收到一个 BLE 写包就回一个 `01 01`。
- 小文件（几 KB）可无脑连续发
- **大文件（如 19KB 照片）必须等上一包的 ACK 到位再发下一包**，否则打印机接收缓冲溢出 → 数据被静默丢弃 → 打印中途卡死 / 只打半张
- 实现参考 `scripts/print-photo.py`、`hprt_gateway.py` 的 `write_flow()`、`niimblue` 版 `hprt_client.ts`

---

## 4. 其他指令（App 流程中观察到，均可选）

| 指令（HEX） | 含义 |
|---|---|
| `1B 1C 26 20 56 31 20 67 65 74 76 61 6C 20 22 70 72 69 6E 74 65 72 5F 6E 61 6D 65 22 0D 0A` | `ESC GS "& V1 getval \"printer_name\""` CRLF — 读打印机名 |
| `1B 1C 26 20 56 31 20 67 65 74 6B 65 79 0D 0A ...` | `ESC GS "& V1 getkey"` CRLF ... — 读密钥/参数块 |
| `1B 12 64` | `ESC DC1 'd'` — 状态查询 |
| `1B 12 73` | `ESC DC1 's'` — 状态查询 |

> 完整指令序列（含 20 条带）见 [`captures/logcat-commands.txt`](captures/logcat-commands.txt)。

---

## 5. 行为与限制

1. **深度休眠**：空闲约 30 秒后固件深度休眠 —— BLE 停止广播；USB 可能掉枚举（设备从总线消失）。**按一下电源键唤醒**即可（USB 重新枚举，队列里的任务会继续）。
2. **频繁连接/断开** 可能让固件停止广播，关机重开（必要时也重启电脑蓝牙）恢复。
3. **无 TSPL/CPCL 文本指令**：固件没有字库，只接受位图（`1D 76 30 30`）。
4. **手机 App 抢占**：汉码 App 会自动重连打印机，BLE 测试前先关手机蓝牙。
5. **标签间隙**：`1D 66 C0 03` 走纸到下一张（GAP 检测）。

---

## 6. 逆向方法（复现路径）

1. **静态**：`jadx` 反编译汉印 Android App（`com.hprt.hmark.toc`）→ `HPRTAndroidSDK`
   （`BTOperator` 握手/XOR、`Check.ChackHands`、`HPRTPrinterHelper` 指令拼接）
2. **动态**：手机连上打印机后 `adb logcat`，App 内嵌 SDK 会把每条发出的指令打成十六进制
   （`Log.d("PrintHMark", "指令:" + hex)`）——这是最快拿到完整指令流的方式
3. **验证**：
   - `probe.py` / `ble-probe.py`：枚举 GATT、确认通道
   - `handshake-print.py`：验证 `set mm` 握手 + XOR 密钥
   - `polarity-probe.py`：用 FF / 00 / AA 三条带裁定位极性
   - `print-photo.py`：真机验证大文件流控

---

## 7. 参考实现

- 核心库：`scripts/hprt_core.py`（位图 → 帧、USB 打印、图片/文字转换）
- BLE 最小示例：`scripts/real-print.py`
- 照片打印：`scripts/print-photo.py`
- TCP 9100 网关：`scripts/hprt_gateway.py` + `scripts/zpl_render.py`
- MCP server：`scripts/mcp_server.py`
