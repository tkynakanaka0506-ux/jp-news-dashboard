"""最初の画面の回廊を、照明1本ごとに描く(Blender/Cycles)。使い方はdesign/README.md"""
import bpy, sys, math, json, random
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view
a=json.loads(sys.argv[-1]); P=a['p']; N=8
C=dict(l=dict(W=3.2,H=3.82,cam=1.78,d0=3.9,sp=.82,f=1.234,rx=1600,ry=1000),
       p=dict(W=1.75,H=4.7,cam=2.05,d0=2.75,sp=.36,f=1.98,rx=800,ry=1300))[P]
W,H,cam,d0,sp=C['W'],C['H'],C['cam'],C['d0'],C['sp']; END=d0+N*sp+a.get('endpad',.15)
bpy.ops.wm.read_factory_settings(use_empty=True); s=bpy.context.scene; s.render.engine='CYCLES'
col=s.collection
def mat(name,**k):
    m=bpy.data.materials.new(name); m.use_nodes=True; b=m.node_tree.nodes['Principled BSDF']
    for n,v in k.items(): b.inputs[n.replace('_',' ')].default_value=v
    return m,m.node_tree,b
def noise(t,scale,vec=(1,1,1),detail=6,rough=.6):
    g=t.nodes.new('ShaderNodeNewGeometry'); mp=t.nodes.new('ShaderNodeMapping'); mp.inputs['Scale'].default_value=vec
    n=t.nodes.new('ShaderNodeTexNoise'); n.inputs['Scale'].default_value=scale; n.inputs['Detail'].default_value=detail; n.inputs['Roughness'].default_value=rough
    t.links.new(g.outputs['Position'],mp.inputs['Vector']); t.links.new(mp.outputs['Vector'],n.inputs['Vector']); return n
def ramp(t,src,lo,hi,a0=.35,a1=.7):
    r=t.nodes.new('ShaderNodeMapRange'); r.inputs['From Min'].default_value=a0; r.inputs['From Max'].default_value=a1; r.inputs['To Min'].default_value=lo; r.inputs['To Max'].default_value=hi
    t.links.new(src,r.inputs['Value']); return r.outputs['Result']
def mathn(t,op,x,y):
    n=t.nodes.new('ShaderNodeMath'); n.operation=op; t.links.new(x,n.inputs[0]); t.links.new(y,n.inputs[1]); return n.outputs[0]
# 床: 磨いた黒い石。ムラと細い擦り傷で反射がわずかに乱れる
floor,t,b=mat('floor',Base_Color=(.012,.013,.015,1),Roughness=.14,IOR=1.65)
big=ramp(t,noise(t,.9,detail=8).outputs['Fac'],.075,.23); fine=ramp(t,noise(t,26).outputs['Fac'],-.02,.05)
r=mathn(t,'ADD',big,fine); t.links.new(r,b.inputs['Roughness'])
bp=t.nodes.new('ShaderNodeBump'); bp.inputs['Strength'].default_value=.05; bp.inputs['Distance'].default_value=.004
t.links.new(noise(t,9,(7,.5,1),3).outputs['Fac'],bp.inputs['Height']); t.links.new(bp.outputs['Normal'],b.inputs['Normal'])
# 天井: ヘアラインの暗い金属
ceil,t,b=mat('ceil',Base_Color=(.20,.205,.215,1),Metallic=1.,Roughness=.36)
t.links.new(ramp(t,noise(t,3,(26,.5,1),4).outputs['Fac'],.27,.44),b.inputs['Roughness'])
# 枠・手すり
frame,t,b=mat('frame',Base_Color=(.10,.103,.11,1),Metallic=1.,Roughness=.30)
t.links.new(ramp(t,noise(t,6,(1,1,.1)).outputs['Fac'],.22,.38),b.inputs['Roughness'])
rail,_,_=mat('rail',Base_Color=(.55,.56,.58,1),Metallic=1.,Roughness=.17)
endm,_,_=mat('end',Base_Color=(.0025,.0026,.003,1),Roughness=.34,IOR=1.18)
void,_,_=mat('void',Base_Color=(.002,.002,.002,1),Roughness=.9)
# ガラス: 映り込みつつ、奥の柱がうっすら透ける
glass=bpy.data.materials.new('glass'); glass.use_nodes=True; t=glass.node_tree; t.nodes.clear()
o=t.nodes.new('ShaderNodeOutputMaterial'); mx=t.nodes.new('ShaderNodeMixShader'); g=t.nodes.new('ShaderNodeBsdfGlossy'); tr=t.nodes.new('ShaderNodeBsdfTransparent'); fr=t.nodes.new('ShaderNodeFresnel')
fr.inputs['IOR'].default_value=1.9; g.inputs['Roughness'].default_value=.035; g.inputs['Color'].default_value=(.8,.83,.88,1); tr.inputs['Color'].default_value=(.42,.44,.48,1)
t.links.new(fr.outputs[0],mx.inputs[0]); t.links.new(tr.outputs[0],mx.inputs[1]); t.links.new(g.outputs[0],mx.inputs[2]); t.links.new(mx.outputs[0],o.inputs[0])
def emit(k,strength=1):
    m=bpy.data.materials.new(f'L{k}'); m.use_nodes=True; t=m.node_tree; t.nodes.clear(); e=t.nodes.new('ShaderNodeEmission'); o=t.nodes.new('ShaderNodeOutputMaterial'); t.links.new(e.outputs[0],o.inputs[0]); e.inputs['Strength'].default_value=strength; return m
def box(x0,x1,y0,y1,z0,z1,m,bev=0):
    me=bpy.data.meshes.new('b'); v=[(x,y,z) for x in(x0,x1) for y in(y0,y1) for z in(z0,z1)]
    me.from_pydata(v,[],[(0,1,3,2),(4,6,7,5),(0,4,5,1),(2,3,7,6),(0,2,6,4),(1,5,7,3)]); me.update(); me.materials.append(m)
    ob=bpy.data.objects.new('b',me); col.objects.link(ob)
    if bev: bv=ob.modifiers.new('v','BEVEL'); bv.width=bev; bv.segments=2
    return ob
LIGHT={k:emit(k) for k in range(N+3)}; SOFT={k:emit(f's{k}') for k in range(N)}   # 0-7 枠 / 8 奥の縁 / 9 補助光 / 10 輪郭光
Y0=-3
# 床板と天井板(目地は実際の隙間)
box(-W-3,W+3,Y0,END,-.2,-.06,void)
y=d0-sp/2-6*sp*2
while y<END:
    box(-W-.02,W+.02,y+.006,min(y+sp*2-.006,END),-.06,0,floor,.003); box(-W,W,y+.012,min(y+sp*2-.012,END),H,H+.05,ceil,.006); y+=sp*2
box(-W-3,W+3,Y0,END,H+.05,H+.2,void)
for sx in(-1,1):
    x=sx*(W+.01); box(min(x,x+sx*.012),max(x,x+sx*.012),Y0,END,0,H,glass)
    X=sx*(W+1.5)
    for k in range(-2,N+1): box(X-.05,X+.05,d0+k*sp-.05,d0+k*sp+.05,0,H,frame)
    box(min(X+sx*.6,X+sx*.7),max(X+sx*.6,X+sx*.7),Y0,END,0,H,void)
    for zz,rad in((.98,.026),(.52,.014)):
        me=bpy.data.curves.new('r','CURVE'); me.dimensions='3D'; me.bevel_depth=rad; me.bevel_resolution=6; sl=me.splines.new('POLY'); sl.points.add(1)
        sl.points[0].co=(sx*(W-.17),Y0,zz,1); sl.points[1].co=(sx*(W-.17),END,zz,1); me.materials.append(rail); col.objects.link(bpy.data.objects.new('r',me))
FW,FD,LW=(.085,.16,.0115) if P=='l' else (.055,.09,.0075)
for k in range(-3,N):
    y=d0+k*sp; ob=[]
    for sx in(-1,1):
        x0,x1=sorted((sx*W,sx*(W-FW))); box(x0,x1,y,y+FD,0,H,frame,.004)
        if k>=0:
            xi=sx*(W-FW); a0,a1=sorted((xi,xi-sx*LW)); box(a0,a1,y+.02,y+.06,0,H-FW,LIGHT[k])
            a0,a1=sorted((sx*(W-FW-.05),sx*(W-FW-.05-.016))); box(a0,a1,y+FD if k<N else y,y+sp,0,.004,SOFT[k])
    box(-W,W,y,y+FD,H-FW,H,frame,.004)
    if k>=0:
        box(-W+FW,W-FW,y+.012,y+.05,H-FW-LW,H-FW,LIGHT[k]); box(-W+FW,W-FW,y+.02,y+.028,0,.003,SOFT[k])
# 奥の壁(見出しが載る黒いパネル)と細い縁
box(-W,W,END,END+.1,0,H,endm); e=.012 if P=='l' else .008; m=.16 if P=='l' else .06
for q in((-W+m,W-m,.08+m*.25,.08+m*.25+e),(-W+m,W-m,H-m-e,H-m)): box(q[0],q[1],END-.03,END-.02,q[2],q[3],LIGHT[8])
for sx in(-1,1):
    x=sx*(W-m); box(min(x,x-sx*e),max(x,x-sx*e),END-.03,END-.02,.08+m*.25,H-m,LIGHT[8])
# 補助光: カメラの後ろの大きく弱い面。輪郭光: ガラスの外から柱の縁を拾う
box(-W*.8,W*.8,-2.4,-.8,H-.03,H-.02,LIGHT[9])
for sx in(-1,1):
    X=sx*(W+1.95); box(X-.01,X+.01,1,END,H*.72,H*.76,LIGHT[10])
cd=bpy.data.cameras.new('c'); co=bpy.data.objects.new('c',cd); col.objects.link(co); co.location=(0,0,cam); co.rotation_euler=(math.pi/2,0,0); s.camera=co
cd.sensor_fit='HORIZONTAL'; cd.sensor_width=36; cd.lens=18*C['f']; cd.clip_start=.05
sc=a.get('scale',1); s.render.resolution_x=int(C['rx']*sc); s.render.resolution_y=int(C['ry']*sc); s.render.resolution_percentage=100
bpy.context.view_layer.update()
def pr(x,z,y): v=world_to_camera_view(s,co,Vector((x,y,z))); return round(v.x,4),round(1-v.y,4)
print('RECT',P,pr(-W+m,H-m,END),pr(W-m,.08+m*.25,END),'near',pr(-W,H,d0),pr(W,0,d0))
s.world=bpy.data.worlds.new('w'); s.world.use_nodes=True
bgn=[n for n in s.world.node_tree.nodes if n.type=='BACKGROUND']
if bgn: bgn[0].inputs[1].default_value=0
c=s.cycles; c.samples=a['spp']; c.use_adaptive_sampling=False; c.use_denoising=True; c.denoiser='OPENIMAGEDENOISE'
c.max_bounces=9; c.glossy_bounces=8; c.diffuse_bounces=3; c.transparent_max_bounces=12; c.caustics_reflective=True; c.sample_clamp_indirect=a.get('clamp',6); c.blur_glossy=.4; s.render.film_transparent=False
s.render.image_settings.file_format='OPEN_EXR'; s.render.image_settings.color_depth='16'; s.render.image_settings.color_mode='RGB'
# 完成状態の明るさ。手前を暗く、奥へ行くほど強くする('mix'で1回で描く)
WT=dict(enumerate({'l':[.10,.20,.34,.46,.60,.74,.88,1.],'p':[.12,.2,.3,.42,.55,.7,.85,1.]}[P]))|{8:0,9:.55,10:.5}
for w in a['lights']:
    for k,m in LIGHT.items():
        on=w in('all','mix') or k==w; st={8:2.2,9:.22,10:3.}.get(k,16.) if on else 0
        if w=='mix': st*=WT.get(k,0)
        [n for n in m.node_tree.nodes if n.type=='EMISSION'][0].inputs['Strength'].default_value=st
    for k,m in SOFT.items(): [n for n in m.node_tree.nodes if n.type=='EMISSION'][0].inputs['Strength'].default_value=3.*(WT[k] if w=='mix' else (w=='all' or k==w))
    s.render.filepath=f"{a['out']}/{P}_{w}.exr"; bpy.ops.render.render(write_still=True); print('done',P,w,flush=True)
