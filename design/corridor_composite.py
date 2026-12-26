"""照明ごとの描画から、完成状態の画像と、動き用の照明シートを作る(使い方はdesign/README.md)

照明シート: 9系統(手前から奥の枠8本+補助光)を、完成状態の明るさに直してから
3x3の白黒タイルに並べた1枚。ページ側は各タイルに倍率を掛けて足すだけでよく、
倍率がすべて1のとき完成状態の画像と一致する。
"""
import os
import sys

import bpy
import numpy as np
from PIL import Image

SRC, OUT, kind = sys.argv[1], sys.argv[2], sys.argv[3]
PREFIX = {"pc": "l", "sp": "p"}[kind]
TILE = {"pc": (1280, 800), "sp": (640, 1040)}[kind]
# 主役=奥へ向かう枠の光(奥ほど強い) / 補助=天井の弱い面 / 輪郭=ガラスの外から柱の縁
WEIGHT = {"pc": [.10, .20, .34, .46, .60, .74, .88, 1.0], "sp": [.12, .2, .3, .42, .55, .7, .85, 1.0]}[kind]


def load(k):
    im = bpy.data.images.load(os.path.abspath(f"{SRC}/{PREFIX}_{k}.exr"))
    w, h = im.size
    a = np.empty(w * h * im.channels, "f")
    im.pixels.foreach_get(a)
    return a.reshape(h, w, -1)[::-1, :, :3].mean(2)


def blur(a, s):
    n = int(s * 3)
    x = np.exp(-.5 * (np.arange(-n, n + 1) / s) ** 2)
    x /= x.sum()

    def one(b):
        size = b.shape[1] + 4 * n
        f = np.fft.irfft(np.fft.rfft(np.pad(b, ((0, 0), (n, n)), "edge"), size) * np.fft.rfft(x, size), size)
        return f[:, 2 * n:2 * n + b.shape[1]]
    return one(one(a).T).T


def smooth(e0, e1, z):
    q = np.clip((z - e0) / (e1 - e0), 0, 1)
    return q * q * (3 - 2 * q)


def tone(light):
    """ページ側のシェーダーと同じ式。変えるときは両方そろえる(render.pyのHERO_JS)。"""
    x = np.clip(1 - np.exp(-light * 1.15), 0, 1) ** (1 / 2.2)
    x = np.clip((x - .012) / .988, 0, 1)
    return x * x * 1.03 / (x + .03)    # 最暗部をなだらかに黒へ(刻みの粗さが模様に見えるのを防ぐ)


layers = [load(k) * WEIGHT[k] for k in range(8)] + [load(9) * .55 + load(10) * .5]
total = sum(layers)
H, W = total.shape
yy, xx = np.mgrid[0:H, 0:W]
u, v = np.abs(xx / W - .5) * 2, yy / H
# 現像: 周辺を落として視線を奥へ集め、床の映り込みを起こす
grade = (1 - .93 * smooth({"pc": .50, "sp": .72}[kind], 1.0, u)) * (1 - .72 * smooth(.24, .0, v))
floor = {"pc": (.655, .80), "sp": (.71, .84)}[kind]
grade *= 1 + 2.1 * smooth(*floor, v) * np.exp(-total * grade * 1.2)
for i, a in enumerate(layers):
    a = a * grade
    hi = np.clip(a - .9, 0, 6)
    layers[i] = np.maximum(a + .05 * blur(hi, 3) + .035 * blur(hi, 14) + .02 * blur(hi, 48), 0)

x = tone(sum(layers))
x = x + np.random.default_rng(3).normal(0, .0055, x.shape) * (1 - x)
rgb = np.stack([x * .965, x * .985 + .002, x + .006], 2)
path = f"{OUT}/hero-{kind}.webp"
Image.fromarray((np.clip(rgb, 0, 1) * 255 + .5).astype("uint8")).save(path, quality=88, method=6)
print(path, os.path.getsize(path) // 1024, "KB")

sheet = Image.new("L", (TILE[0] * 3, TILE[1] * 3))
for i, a in enumerate(layers):
    small = np.asarray(Image.fromarray(a.astype("f")).resize(TILE, Image.LANCZOS))
    code = (np.clip(small, 0, 6) / 6) ** (1 / 2.8)    # 暗い側を細かく残す(粗いと暗部に四角いむらが出る)
    sheet.paste(Image.fromarray((code * 255 + .5).astype("uint8")), ((i % 3) * TILE[0], (i // 3) * TILE[1]))
path = f"{OUT}/hero-{kind}-lights.webp"
sheet.save(path, quality=96, method=6)
print(path, os.path.getsize(path) // 1024, "KB", sheet.size)
