# 最初の画面の背景

`assets/hero-pc.webp`（横長）と `assets/hero-sp.webp`（縦長）の作り方。サイトの生成には不要で、
背景を作り直すときだけ使う。素材はすべてコードで描いており、外部の画像や3Dモデルは使っていない。

```bash
python3.13 -m venv v && v/bin/pip install bpy==5.3.1 pillow numpy
mkdir -p design/out
v/bin/python design/corridor_scene.py '{"p":"l","lights":[8,7,6,5,4,3,2,1,0,9,10],"spp":64,"out":"design/out"}'
v/bin/python design/corridor_scene.py '{"p":"p","lights":[8,7,6,5,4,3,2,1,0,9,10],"spp":64,"out":"design/out"}'
v/bin/python design/corridor_composite.py pc assets/hero-pc.webp
v/bin/python design/corridor_composite.py sp assets/hero-sp.webp
```

照明の番号: 0〜7 = 手前から奥の枠、8 = 奥の面の縁（ページではCSSで描くため合成しない）、
9 = 補助の光、10 = 柱の輪郭を拾う光。

見出しが載る奥の面の位置は、`corridor_scene.py` が `RECT` として出力する。構図を変えたら
`newssite/style.css` の `--door-l/t/w/h` も合わせる。
