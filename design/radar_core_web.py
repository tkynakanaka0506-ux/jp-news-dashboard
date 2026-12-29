# 描いた画像を画面用に直す: key.png → core.webp、glow.png の明るさ → core-lights.webp の透明度
import sys
import numpy as np
from PIL import Image
src, dst = sys.argv[1], sys.argv[2]
Image.open(f"{src}/key.png").convert("RGBA").save(f"{dst}/core.webp", quality=86, method=6)
g = np.asarray(Image.open(f"{src}/glow.png").convert("RGBA")).astype(float) / 255
light = np.clip((g[..., :3].max(-1) * g[..., 3]) ** .8 * 1.25, 0, 1)
a = np.zeros((*light.shape, 4), "uint8"); a[..., :3] = 255; a[..., 3] = light * 255
Image.fromarray(a).save(f"{dst}/core-lights.webp", quality=80, method=6)
