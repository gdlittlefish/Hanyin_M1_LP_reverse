# -*- coding: utf-8 -*-
"""模拟第三方软件：向网关 127.0.0.1:9100 发送一个 ZPL 打印作业"""
import sys, socket, time, os
sys.stdout.reconfigure(encoding="utf-8")
from PIL import Image, ImageDraw, ImageFont

S = 4
W, H = 320 * S, 480 * S
img = Image.new("L", (W, H), 255)
d = ImageDraw.Draw(img)
FONT_SERIF = os.environ.get("HPRT_SERIF_FONT", r"C:\Windows\Fonts\georgia.ttf")
FONT_SONG = os.environ.get("HPRT_SONG_FONT", r"C:\Windows\Fonts\simsun.ttc")

def _font(path, size, index=0):
    try:
        return ImageFont.truetype(path, size, index=index)
    except Exception:
        try:
            return ImageFont.load_default(size=size)
        except TypeError:
            return ImageFont.load_default()

serif = _font(FONT_SERIF, 44 * S)
song = _font(FONT_SONG, 18 * S)

def center(y, text, font):
    box = d.textbbox((0, 0), text, font=font)
    d.text(((W - (box[2]-box[0])) / 2 - box[0], y * S), text, font=font, fill=0)

d.rectangle([4*S, 4*S, 316*S, 476*S], outline=0, width=3*S)
center(40, "GATEWAY", serif)
center(105, "OK!", serif)
center(160, "第三方软件打印测试", song)
center(195, "ZPL → M1 翻译成功", song)
center(240, time.strftime("%Y.%m.%d %H:%M:%S"), song)
for i, x in enumerate(range(60, 260, 14)):
    d.rectangle([x*S, 290*S, (x+7)*S, 330*S], fill=0 if i % 2 == 0 else 255)

small = img.resize((320, 480), Image.LANCZOS).point(lambda p: 0 if p < 160 else 255, mode="L")
# ZPL 规范：bit 1 = 黑。PIL 黑像素(0) → ZPL 位 1
zpl_data = small.point(lambda p: 255 if p < 160 else 0).convert("1").tobytes()
hexdata = zpl_data.hex().upper()

zpl = (
    "^XA\n"
    "^PW320\n^LL480\n^LT0\n^MNY\n"
    # ^GFA: 压缩方式,总字节数,每行字节数,行数
    "^FO0,0^GFA,19200,40,480,\n" + hexdata + "\n"
    "^PQ1\n"
    "^XZ\n"
)

s = socket.create_connection(("127.0.0.1", 9100), timeout=10)
s.sendall(zpl.encode("latin-1"))
s.shutdown(socket.SHUT_WR)
s.settimeout(5)
try:
    r = s.recv(1024)
except Exception:
    pass
s.close()
print(f"ZPL job sent ({len(zpl)} bytes)")
