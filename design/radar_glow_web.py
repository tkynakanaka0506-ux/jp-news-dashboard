# 光の計算結果(aura.exr・title.exr)を、黒を透明にした画像にする: 色 = 光の色、透明度 = 光の強さ
# 使い方: python radar_glow_web.py <入力フォルダ> <出力フォルダ>
import os, sys
import bpy, numpy as np
from PIL import Image
src, dst = sys.argv[1:3]
def load(name):
    im = bpy.data.images.load(os.path.abspath(f"{src}/{name}.exr")); w, h = im.size
    return np.array(im.pixels[:], "f").reshape(h, w, 4)[::-1, :, :3]
def save(a, fade, name, q):
    a = 1 - np.exp(-a)                              # 強い光ほど白へ近づく(写真の写り方)
    a = np.where(a < .0031308, a * 12.92, 1.055 * np.power(np.maximum(a, 1e-8), 1 / 2.4) - .055) * fade[..., None]
    m = a.max(-1); out = np.zeros((*m.shape, 4), "uint8")
    out[..., :3] = np.clip(a / np.maximum(m, 1e-4)[..., None], 0, 1) * 255; out[..., 3] = np.clip(m, 0, 1) * 255
    Image.fromarray(out).save(f"{dst}/{name}.webp", quality=q, method=6); print(name, out.shape)
def grid(a): return np.mgrid[-1:1:a.shape[0] * 1j, -1:1:a.shape[1] * 1j]

a = load("aura"); y, x = grid(a); l = a.max(-1, keepdims=True)
a = a * (l / .2) ** .55 * 4                         # もやの濃い所と薄い所の差を強める
save(a, np.clip((1 - np.hypot(x, y)) / .62, 0, 1) ** 2.6, "core-aura", 82)   # 端で必ず消えるようにする
a = load("title"); y, x = grid(a)
save(a * 1.5, np.clip((1 - abs(x)) / .05, 0, 1) * np.clip((1 - abs(y)) / .3, 0, 1), "title", 88)
