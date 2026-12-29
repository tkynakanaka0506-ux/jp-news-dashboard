# 最初の画面の背景

`assets/hero-pc.webp`（横長）と `assets/hero-sp.webp`（縦長）、動き用の照明シート
`assets/hero-*-lights.webp` の作り方。サイトの生成には不要で、
背景を作り直すときだけ使う。素材はすべてコードで描いており、外部の画像や3Dモデルは使っていない。

```bash
python3.13 -m venv v && v/bin/pip install bpy==5.3.1 pillow numpy
mkdir -p design/out
v/bin/python design/corridor_scene.py '{"p":"l","lights":[8,7,6,5,4,3,2,1,0,9,10],"spp":64,"out":"design/out"}'
v/bin/python design/corridor_scene.py '{"p":"p","lights":[8,7,6,5,4,3,2,1,0,9,10],"spp":64,"out":"design/out"}'
v/bin/python design/corridor_composite.py design/out assets pc
v/bin/python design/corridor_composite.py design/out assets sp
```

照明の番号: 0〜7 = 手前から奥の枠、8 = 奥の面の縁（ページではCSSで描くため合成しない）、
9 = 補助の光、10 = 柱の輪郭を拾う光。

見出しが載る奥の面の位置は、`corridor_scene.py` が `RECT` として出力する。構図を変えたら
`newssite/style.css` の `--door-l/t/w/h` も合わせる。

## 動きの仕組み

照明シートは、照明9系統を白黒で3x3に並べた1枚。ページ側（`newssite/render.py` の `HERO_JS`）が
系統ごとに倍率を掛けて足し合わせる。倍率がすべて1なら完成状態の画像と一致する。
明るさの記録方法（6倍・2.8乗）と仕上げの式（`tone`）は、作る側と表示する側で同じにすること。

# 開示レーダーの計器

`radar/core.webp`（金属とガラスの本体）と `radar/core-lights.webp`（灯りが金属に回った分だけの型。
色は `radar/index.html` の CSS で付ける）の作り方。上と同じ準備をしてから使う。

```bash
mkdir -p design/out
v/bin/python design/radar_core.py design/out 960 90
v/bin/python design/radar_core_web.py design/out radar
```

寸法の1は、画面の円（SVGの±200）の100にあたる。輪は1.72、点は0.78〜1.33の位置に重なるので、
形を変えたら `radar/index.html` の `ring(172,…)` と点の半径も合わせる。

# 開示レーダーのオーラと題名

`radar/core-aura.webp`（計器の裏の照明が壁に反射し、もやに散る光）と `radar/title.webp`
（題名「開示レーダー」。`radar_title.py` の線の座標から起こした専用の文字を、金属の立体にして裏から照らしたもの）。

```bash
v/bin/pip install shapely
v/bin/python design/radar_aura.py design/out 1100 72    # 約7分
v/bin/python design/radar_title.py design/out 1500 56   # 約1分
v/bin/python design/radar_glow_web.py design/out radar
```

オーラの画像の幅は、計器の直径の2.75倍（`radar/index.html` の `.aura`）。題名の大きさが変わったら `<img>` の width・height も直す。
