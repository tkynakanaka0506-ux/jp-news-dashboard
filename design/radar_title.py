# 題名「開示レーダー」を描く。文字は既製の書体ではなく、下の線の座標から起こした専用の形。
# 金属の板から削り出した立体の文字を壁から浮かせ、裏の照明で壁を照らす(計器のオーラと同じ光)。
# 使い方: python radar_title.py <出力フォルダ> <横幅px> <サンプル数>  (必要なもの: bpy, shapely)
import math, os, sys
import bpy
from shapely.geometry import LineString
from shapely.affinity import affine_transform
from shapely.ops import unary_union

out, W, spp = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); os.makedirs(out, exist_ok=True)
T, WIDE, SLANT = 9.4, 1.22, .2   # 線の太さ(文字の高さ100に対して)、横への広がり、前への傾き
# 1かたまりずつ (送り幅, 線の座標の並び)。左下が原点。「レー」「ダー」は長い横線でつなぐ
GLYPH = [
    (112, [[(4, 0), (4, 95), (42, 95), (42, 62), (4, 62)], [(4, 78.5), (42, 78.5)],
           [(56, 62), (94, 62)], [(56, 78.5), (94, 78.5)], [(56, 62), (56, 95), (94, 95), (94, 10), (89, 4.7), (80, 4.7)],
           [(20, 44), (78, 44)], [(15, 24), (83, 24)], [(38, 44), (38, 18), (27, 0)], [(61, 44), (61, 0)]]),
    (112, [[(16, 90), (82, 90)], [(0, 61), (98, 61)], [(50, 61), (50, 10), (45, 4.7), (32, 4.7)], [(27, 43), (10, 10)], [(72, 43), (89, 10)]]),
    (186, [[(8, 100), (8, 13), (15, 4.7), (28, 4.7), (71, 48), (176, 48)]]),
    (190, [[(34, 100), (4, 50)], [(26, 85), (76, 85), (76, 75), (61, 38), (24, 0)], [(24, 59), (56, 40)], [(84, 104), (89, 91)], [(97, 104), (102, 91)], [(78, 48), (186, 48)]]),
]
shapes, x = [], 0
for adv, lines in GLYPH:
    # 横線の端も傾きに沿って斜めに切れるよう、まっすぐな形を作ってから傾ける
    g = unary_union([LineString([(a * WIDE + x, b) for a, b in l]).buffer(T / 2, cap_style=2, join_style=2, mitre_limit=2.2) for l in lines])
    shapes.append(affine_transform(g, [1, SLANT, 0, 1, 0, 0])); x += adv * WIDE
width = x + 10

s = bpy.context.scene
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
def polys(g): return list(g.geoms) if hasattr(g, 'geoms') else [g]
def solid(g, z, half, bevel, mat):
    c = bpy.data.curves.new('t', 'CURVE'); c.dimensions = '2D'; c.fill_mode = 'BOTH'; c.extrude = half; c.bevel_depth = bevel; c.bevel_resolution = 3; c.offset = -bevel
    for p in polys(g):
        for r in [p.exterior, *p.interiors]:
            pts = list(r.coords)[:-1]; sp = c.splines.new('POLY'); sp.points.add(len(pts) - 1); sp.use_cyclic_u = True
            for q, (a, b) in zip(sp.points, pts): q.co = (a - width / 2, b - 50, 0, 1)
    o = bpy.data.objects.new('t', c); o.location.z = z; s.collection.objects.link(o); c.materials.append(mat); return o
def material(name, color, metallic, rough):
    m = bpy.data.materials.new(name); m.use_nodes = True; b = m.node_tree.nodes['Principled BSDF']
    b.inputs['Base Color'].default_value = (*color, 1); b.inputs['Metallic'].default_value = metallic; b.inputs['Roughness'].default_value = rough; return m
def glow(name, color, power):
    m = bpy.data.materials.new(name); m.use_nodes = True; t = m.node_tree; t.nodes.clear()
    e = t.nodes.new('ShaderNodeEmission'); o = t.nodes.new('ShaderNodeOutputMaterial'); e.inputs[0].default_value = (*color, 1); e.inputs[1].default_value = power; t.links.new(e.outputs[0], o.inputs[0]); return m

metal = material('metal', (.84, .90, .95), 1, .16)
back = glow('back', (.13, .56, 1), 5.5)
for g in shapes:
    solid(g, 15, 9, 1.7, metal)
    b = solid(g.buffer(-1.2, join_style=2), 2.6, .3, 0, back); b.visible_camera = False

# 壁: ヘアラインのある暗い金属
wall = material('wall', (.15, .17, .20), .5, .45); t = wall.node_tree; b = t.nodes['Principled BSDF']
tc = t.nodes.new('ShaderNodeTexCoord'); mp = t.nodes.new('ShaderNodeMapping'); mp.inputs['Scale'].default_value = (.004, .5, 1)
n = t.nodes.new('ShaderNodeTexNoise'); n.inputs['Scale'].default_value = 2; n.inputs['Detail'].default_value = 7; bu = t.nodes.new('ShaderNodeBump'); bu.inputs['Strength'].default_value = .35
t.links.new(tc.outputs['Object'], mp.inputs[0]); t.links.new(mp.outputs[0], n.inputs[0]); t.links.new(n.outputs[0], bu.inputs['Height']); t.links.new(bu.outputs[0], b.inputs['Normal'])
bpy.ops.mesh.primitive_plane_add(size=3000, location=(0, 0, -6)); bpy.context.object.data.materials.append(wall); room = bpy.context.object

# 正面の映り込み: 上が明るく下が暗い大きな板(文字の面に縦の階調が付く)。壁は照らさない
card = bpy.data.materials.new('card'); card.use_nodes = True; t = card.node_tree; t.nodes.clear()
e = t.nodes.new('ShaderNodeEmission'); o = t.nodes.new('ShaderNodeOutputMaterial'); t.links.new(e.outputs[0], o.inputs[0]); tc = t.nodes.new('ShaderNodeTexCoord'); sx = t.nodes.new('ShaderNodeSeparateXYZ'); cr = t.nodes.new('ShaderNodeValToRGB')
t.links.new(tc.outputs['Generated'], sx.inputs[0]); t.links.new(sx.outputs['Y'], cr.inputs[0]); t.links.new(cr.outputs[0], e.inputs[0]); e.inputs[1].default_value = 1.25
R = cr.color_ramp; R.elements[0].position = .575; R.elements[0].color = (.045, .19, .34, 1); R.elements[1].position = .735; R.elements[1].color = (1, 1, 1, 1)
k = R.elements.new(.648); k.color = (.26, .52, .72, 1); k = R.elements.new(.672); k.color = (.74, .90, .98, 1)
bpy.ops.mesh.primitive_plane_add(size=1, location=(0, 0, 1500)); c = bpy.context.object; c.scale = (9000, 1500, 1); c.data.materials.append(card); c.visible_camera = False; c.visible_diffuse = False
lk = bpy.data.collections.new('letters')
for q in s.collection.objects:
    if q.type == 'CURVE' and q.active_material == metal: lk.objects.link(q)
c.light_linking.receiver_collection = lk
def key(loc, size, power, color):
    l = bpy.data.lights.new('k', 'AREA'); l.size = size; l.energy = power; l.color = color; q = bpy.data.objects.new('k', l); q.location = loc
    q.rotation_euler = (-__import__('mathutils').Vector(loc)).to_track_quat('-Z', 'Y').to_euler(); s.collection.objects.link(q); q.light_linking.receiver_collection = lk
key((-260, 330, 260), 90, 2.2e6, (1, 1, 1)); key((380, -210, 160), 80, 1.1e6, (.35, .75, 1))

# カメラ: 左下のやや近くから見上げ、文字の側面(厚み)を見せる
from mathutils import Matrix, Vector
cam = bpy.data.cameras.new('c'); co = bpy.data.objects.new('c', cam); co.location = (-190, -150, 940); s.collection.objects.link(co); s.camera = co
back_ = (co.location - Vector((0, 0, 8))).normalized(); right = Vector((0, 1, 0)).cross(back_).normalized()
co.rotation_euler = Matrix((right, back_.cross(right), back_)).transposed().to_euler()
VW, VH = width + 110, 226; cam.shift_x = -.012; cam.angle = 2 * math.atan(VW / 2 / co.location.length); cam.clip_end = 5000
s.world = bpy.data.worlds.new('w'); s.world.use_nodes = True; s.world.node_tree.nodes['Background'].inputs[1].default_value = 0
s.render.engine = 'CYCLES'; s.render.resolution_x = W; s.render.resolution_y = round(W * VH / VW)
c = s.cycles; c.samples = spp; c.use_denoising = True; c.denoiser = 'OPENIMAGEDENOISE'; c.max_bounces = 6; c.sample_clamp_indirect = 8
s.view_settings.view_transform = 'Standard'; s.render.image_settings.file_format = 'OPEN_EXR'; s.render.image_settings.color_depth = '32'
s.render.filepath = os.path.abspath(f'{out}/title.exr'); bpy.ops.render.render(write_still=True)
