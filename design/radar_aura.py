# 計器の裏に仕込んだ照明が、暗い壁に反射し、薄いもやに散る様子を描く(radar_core.pyの形をそのまま使う)。
# 使い方: python radar_aura.py <出力フォルダ> <大きさpx> <サンプル数>
# 1単位 = 画面のSVG(viewBox ±200)の100。画像は±2.2の範囲。
import bpy, sys, math, os
out, size, spp = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
bpy.ops.wm.read_factory_settings(use_empty=True)
s = bpy.context.scene; s.render.engine = 'CYCLES'; col = s.collection

def metal(name, base, rough, aniso=0.0, groove=0.0, scale=60):
    m = bpy.data.materials.new(name); m.use_nodes = True; t = m.node_tree; b = t.nodes['Principled BSDF']
    b.inputs['Base Color'].default_value = (*base, 1); b.inputs['Metallic'].default_value = 1; b.inputs['Roughness'].default_value = rough
    if aniso:  # 旋盤で削った面: 光が放射状に伸びる
        b.inputs['Anisotropic'].default_value = aniso
        g = t.nodes.new('ShaderNodeTangent'); g.direction_type = 'RADIAL'; g.axis = 'Z'; t.links.new(g.outputs[0], b.inputs['Tangent'])
    if groove:
        w = t.nodes.new('ShaderNodeTexWave'); w.wave_type = 'RINGS'; w.rings_direction = 'Z'; w.inputs['Scale'].default_value = scale
        c = t.nodes.new('ShaderNodeTexCoord'); t.links.new(c.outputs['Object'], w.inputs['Vector'])
        p = t.nodes.new('ShaderNodeBump'); p.inputs['Strength'].default_value = groove; p.inputs['Distance'].default_value = .004
        t.links.new(w.outputs['Color'], p.inputs['Height']); t.links.new(p.outputs[0], b.inputs['Normal'])
    return m

def lathe(profile, mat, n=720):
    v = [(r * math.cos(a), r * math.sin(a), z) for r, z in profile for a in (2 * math.pi * k / n for k in range(n))]
    f = [(i * n + k, i * n + (k + 1) % n, (i + 1) * n + (k + 1) % n, (i + 1) * n + k) for i in range(len(profile) - 1) for k in range(n)]
    me = bpy.data.meshes.new('l'); me.from_pydata(v, [], f); me.materials.append(mat); me.shade_smooth()
    me.set_sharp_from_angle(angle=math.radians(22)); o = bpy.data.objects.new('l', me); col.objects.link(o); return o

def curve(points, seg=6):  # 角に丸みを付ける
    r = [points[0]]
    for a, b, c in zip(points, points[1:], points[2:]):
        la, lc = math.dist(a, b), math.dist(b, c); d = min(.014, la * .4, lc * .4)
        p = [b[i] + (a[i] - b[i]) * d / la for i in (0, 1)]; q = [b[i] + (c[i] - b[i]) * d / lc for i in (0, 1)]
        r += [tuple((1 - t) ** 2 * p[i] + 2 * t * (1 - t) * b[i] + t * t * q[i] for i in (0, 1)) for t in (k / seg for k in range(seg + 1))]
    return r + [points[-1]]

frame = metal('frame', (.17, .20, .25), .34, .75)
dark = metal('dark', (.035, .045, .06), .42, .6)
dish = metal('dish', (.075, .105, .15), .36, .85, .35, 34)
steel = metal('steel', (.62, .70, .80), .36, .3)

# 外枠 → 溝 → くぼんだ文字盤 → 中央のガラス
lathe(curve([(2.06, -.3), (2.06, .10), (1.99, .17), (1.955, .17), (1.955, .11), (1.80, .11), (1.80, .20), (1.74, .23), (1.70, .20), (1.675, .06), (1.675, -.10)]), frame)
lathe(curve([(1.675, -.10), (1.485, -.10)]), dark)
lathe(curve([(1.485, -.10), (1.485, .05), (1.465, .10), (1.43, .10), (1.405, .055), (1.40, -.01), (.80, -.12), (.765, -.12)]), dish)
lathe(curve([(.80, -.13), (.79, .10), (.765, .15), (.735, .15), (.705, .10), (.695, .0)]), steel)
# 枠の刻み
for k in range(120):
    a = 2 * math.pi * k / 120; long = k % 10 == 0
    bpy.ops.mesh.primitive_cube_add(size=1); o = bpy.context.object
    o.scale = (.115 if long else .07, .030 if long else .014, .03); r = 1.8775 if long else 1.90
    o.location = (r * math.cos(a), r * math.sin(a), .115); o.rotation_euler = (0, 0, a); o.data.materials.append(steel)
    m = o.modifiers.new('b', 'BEVEL'); m.width = .006; m.segments = 2
# 中央の黒いガラス
g = bpy.data.materials.new('glass'); g.use_nodes = True; b = g.node_tree.nodes['Principled BSDF']
b.inputs['Base Color'].default_value = (.004, .008, .014, 1); b.inputs['Roughness'].default_value = .06; b.inputs['Coat Weight'].default_value = 1; b.inputs['Coat Roughness'].default_value = .02
dome = lathe([(.70 * math.sin(t), .02 + .16 * math.cos(t)) for t in (math.pi / 2 * k / 40 for k in range(41, 0, -1))][1:] + [(.0001, .18)], g)

# 光る溝(照明シートのときだけ点く)
em = bpy.data.materials.new('em'); em.use_nodes = True; t = em.node_tree; t.nodes.clear()
e = t.nodes.new('ShaderNodeEmission'); o = t.nodes.new('ShaderNodeOutputMaterial'); t.links.new(e.outputs[0], o.inputs[0])
TUBE = .16  # 溝の縁より少し上に置き、文字盤と外枠にも光を回す
tube = lathe([(1.58 + .05 * math.cos(q), TUBE + .05 * math.sin(q)) for q in (2 * math.pi * k / 24 for k in range(25))], em); tube.visible_camera = False

def area(name, loc, sx, sy, power, color):
    l = bpy.data.lights.new(name, 'AREA'); l.shape = 'RECTANGLE'; l.size = sx; l.size_y = sy; l.energy = power; l.color = color
    o = bpy.data.objects.new(name, l); o.location = loc; col.objects.link(o)
    from mathutils import Vector
    o.rotation_euler = (-Vector(loc)).to_track_quat('-Z', 'Y').to_euler(); return o
keys = [area('key', (-3.4, 4.2, 4.6), 3.2, .9, 210, (.80, .92, 1)),        # 主役の光(左上)
        area('fill', (4.6, 1.0, 3.6), 1.0, 3.6, 34, (.45, .68, 1)),        # 弱い補助の光(右)
        area('rim', (2.2, -5.2, 2.0), 3.0, .5, 95, (1, .80, .58)),
        area('top', (0, .6, 7), 7, 7, 60, (.62, .80, 1))]          # 正面から薄く当て、平らな面と刻みを見せる         # 輪郭の光(右下、わずかに暖色)

# 右と正面の光は中央のガラスに写り込ませない(数字の後ろが白くなるため)
link = bpy.data.collections.new('front'); [link.objects.link(o) for o in col.objects if o.type == 'MESH' and o is not dome and o is not tube]
for k in (keys[1], keys[-1]): k.light_linking.receiver_collection = link

for k in keys: k.hide_render = True
e.inputs['Strength'].default_value = 0
# 裏の照明: 途切れのない輪ではなく、場所ごとに強さの違う灯り
ring = bpy.data.materials.new('ring'); ring.use_nodes = True; t = ring.node_tree; t.nodes.clear()
re = t.nodes.new('ShaderNodeEmission'); ro = t.nodes.new('ShaderNodeOutputMaterial'); t.links.new(re.outputs[0], ro.inputs[0])
tc = t.nodes.new('ShaderNodeTexCoord'); no = t.nodes.new('ShaderNodeTexNoise'); no.inputs['Scale'].default_value = .55; no.inputs['Detail'].default_value = 1
mr = t.nodes.new('ShaderNodeMapRange'); mr.inputs['From Min'].default_value = .32; mr.inputs['From Max'].default_value = .68; mr.inputs['To Min'].default_value = 5; mr.inputs['To Max'].default_value = 46
t.links.new(tc.outputs['Object'], no.inputs['Vector']); t.links.new(no.outputs['Fac'], mr.inputs['Value']); t.links.new(mr.outputs[0], re.inputs['Strength'])
re.inputs['Color'].default_value = (.13, .56, 1, 1)
lathe([(1.93 + .035 * math.cos(q), -.42 + .035 * math.sin(q)) for q in (2 * math.pi * k / 16 for k in range(17))], ring).visible_camera = False
# 暗い壁: ヘアラインと細かなむらのある金属板
wall = bpy.data.materials.new('wall'); wall.use_nodes = True; t = wall.node_tree; b = t.nodes['Principled BSDF']
b.inputs['Base Color'].default_value = (.16, .18, .21, 1); b.inputs['Metallic'].default_value = .55; b.inputs['Roughness'].default_value = .42
tc = t.nodes.new('ShaderNodeTexCoord'); mp = t.nodes.new('ShaderNodeMapping'); mp.inputs['Scale'].default_value = (.35, 9, 1); mp.inputs['Rotation'].default_value = (0, 0, .5)
n1 = t.nodes.new('ShaderNodeTexNoise'); n1.inputs['Scale'].default_value = 14; n1.inputs['Detail'].default_value = 8
n2 = t.nodes.new('ShaderNodeTexNoise'); n2.inputs['Scale'].default_value = 1.3; n2.inputs['Detail'].default_value = 5
mx = t.nodes.new('ShaderNodeMath'); mx.operation = 'MULTIPLY_ADD'; mx.inputs[1].default_value = .35
bu = t.nodes.new('ShaderNodeBump'); bu.inputs['Strength'].default_value = .5; bu.inputs['Distance'].default_value = .03
t.links.new(tc.outputs['Object'], mp.inputs['Vector']); t.links.new(mp.outputs[0], n1.inputs['Vector']); t.links.new(tc.outputs['Object'], n2.inputs['Vector'])
t.links.new(n1.outputs['Fac'], mx.inputs[0]); t.links.new(n2.outputs['Fac'], mx.inputs[2]); t.links.new(mx.outputs[0], bu.inputs['Height']); t.links.new(bu.outputs[0], b.inputs['Normal'])
bpy.ops.mesh.primitive_plane_add(size=16, location=(0, 0, -.85)); bpy.context.object.data.materials.append(wall)
# 薄いもや: むらのある煙に光が散る
fog = bpy.data.materials.new('fog'); fog.use_nodes = True; t = fog.node_tree; t.nodes.clear()
vs = t.nodes.new('ShaderNodeVolumeScatter'); vo = t.nodes.new('ShaderNodeOutputMaterial'); vs.inputs['Anisotropy'].default_value = .25; t.links.new(vs.outputs[0], vo.inputs['Volume'])
tc = t.nodes.new('ShaderNodeTexCoord'); no = t.nodes.new('ShaderNodeTexNoise'); no.inputs['Scale'].default_value = 1.5; no.inputs['Detail'].default_value = 7; no.inputs['Distortion'].default_value = .7
mr = t.nodes.new('ShaderNodeMapRange'); mr.inputs['From Min'].default_value = .42; mr.inputs['From Max'].default_value = .72; mr.inputs['To Min'].default_value = .015; mr.inputs['To Max'].default_value = .8
t.links.new(tc.outputs['Object'], no.inputs['Vector']); t.links.new(no.outputs['Fac'], mr.inputs['Value']); t.links.new(mr.outputs[0], vs.inputs['Density'])
bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, -.2)); o = bpy.context.object; o.scale = (13, 13, 1.25); bpy.ops.object.transform_apply(location=False, scale=True); o.data.materials.append(fog)

cd = bpy.data.cameras.new('c'); cd.type = 'ORTHO'; cd.ortho_scale = 11; co = bpy.data.objects.new('c', cd); co.location = (0, 0, 10); col.objects.link(co); s.camera = co
s.world = bpy.data.worlds.new('w'); s.world.use_nodes = True; s.world.node_tree.nodes['Background'].inputs[1].default_value = 0
s.render.resolution_x = s.render.resolution_y = size
c = s.cycles; c.samples = spp; c.use_denoising = True; c.denoiser = 'OPENIMAGEDENOISE'; c.max_bounces = 5; c.volume_bounces = 1; c.sample_clamp_indirect = 6
s.view_settings.view_transform = 'Standard'; s.render.image_settings.file_format = 'OPEN_EXR'; s.render.image_settings.color_depth = '32'
s.render.filepath = os.path.abspath(f'{out}/aura.exr'); bpy.ops.render.render(write_still=True)
