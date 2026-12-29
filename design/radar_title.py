# 題名「開示レーダー」の画像を描く。元は既製の書体。丸い角を直角に置き換え、面取り・金属・光はBlenderで計算する
#   1) 書体 WDXL Lubrifont JP N(Google Fonts、SIL OFL)を lub.ttf として置く
#   2) python radar_title.py lub.ttf title.png 1280   (要 bpy, fonttools, skia-pathops。約30秒)
#   3) title.png を WebP(品質90)にして radar/title.webp へ
import bpy,bmesh,math,mathutils,os,sys
from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.ttLib.removeOverlaps import removeOverlaps
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
TOL=5
def square(src,out,cut=0):
    """丸い角を、両側の線を延ばした交点に置き換える(丸い端は四角い端にする)。cut>0なら外側の直角を斜めに落とす"""
    f=TTFont(src);u=subset.Subsetter(subset.Options());u.populate(text='開示レーダー');u.subset(f);removeOverlaps(f);g=f.getGlyphSet();G=f['glyf']
    sub=lambda a,b:(a[0]-b[0],a[1]-b[1]);L=lambda v:math.hypot(*v);X=lambda a,b:a[0]*b[1]-a[1]*b[0];dot=lambda a,b:a[0]*b[0]+a[1]*b[1]
    for n in f.getGlyphOrder():
        p=RecordingPen();g[n].draw(p)
        if not p.value:continue
        t=TTGlyphPen(None);C=[];pos=None
        for op,a in p.value:
            if op=='moveTo':S=[];C.append(S);pos=start=a[0]
            elif op=='lineTo':S.append(('L',pos,a[0],[]));pos=a[0]
            elif op=='qCurveTo':S.append(('C',pos,a[-1],list(a[:-1])));pos=a[-1]
            elif op=='closePath' and pos!=start:S.append(('L',pos,start,[]))
        for S in C:
            # 短い線は角の丸みの一部とみなす。続く線は残し、間の曲がりを1つの角にまとめる
            S=[s if s[0]=='L' and L(sub(s[2],s[1]))>=26 else ('C',)+s[1:] for s in S if s[1]!=s[2]]
            k=next(i for i,s in enumerate(S) if s[0]=='L');S=S[k:]+S[:k];pts=[];i=0
            while i<len(S):
                a=S[i];j=i+1;run=[];sq=[]
                while j<len(S) and S[j][0]=='C':
                    c0,o,c1=S[j][1],S[j][3],S[j][2];run+=[c0,*o,c1]
                    if o: # 曲線の両端の接線の交点=丸める前の角
                        u,v=sub(o[0],c0),sub(c1,o[-1]);w=X(u,v)
                        if abs(w)/(L(u)*L(v) or 1)>.3:k=X(sub(c1,c0),v)/w;o=[(c0[0]+u[0]*k,c0[1]+u[1]*k)]
                    sq+=[c0,*o,c1];j+=1
                b=S[j%len(S)];da=sub(a[2],a[1]);db=sub(b[2],b[1]);c=X(da,db);na=L(da);nb=L(db)
                path=[a[1],*[q for k,q in enumerate([a[2],*run,b[1]]) if k==0 or L(sub(q,([a[2],*run,b[1]])[k-1]))>2],b[2]]
                turn=[X(sub(path[k],path[k-1]),sub(path[k+1],path[k]))/(L(sub(path[k],path[k-1]))*L(sub(path[k+1],path[k])) or 1) for k in range(1,len(path)-1)] if run else []
                if not run:pts.append(a[2])
                elif max(turn)>.2 and min(turn)<-.2 or -.95<dot(da,db)/na/nb<-.5: # 凹凸のある部分は、字の形が変わらないよう元の点をつなぐ
                    q=[a[2],*sq,b[1]];q=[v for k,v in enumerate(q) if k==0 or L(sub(v,q[k-1]))>3];ch=True
                    while ch:
                        ch=False
                        for k in range(1,len(q)-1):
                            d=sub(q[k+1],q[k-1])
                            if abs(X(d,sub(q[k],q[k-1])))/(L(d) or 1)<TOL:q.pop(k);ch=True;break
                    pts+=q
                elif abs(c)/na/nb>.12:
                    k=X(sub(b[1],a[1]),db)/c;q=(a[1][0]+da[0]*k,a[1][1]+da[1]*k)
                    if min(L(sub(q,a[2])),L(sub(q,b[1])))<190:pts.append(q)
                    else:pts+=[a[2],b[1]]
                else: # 平行な2本の間=丸い端
                    ua=(da[0]/na,da[1]/na);e=max(dot(sub(r,a[2]),ua) for r in run) if dot(da,db)<0 else 0
                    if dot(da,db)<0:
                        e2=e-dot(sub(b[1],a[2]),ua);pts+=[(a[2][0]+ua[0]*e,a[2][1]+ua[1]*e),(b[1][0]+ua[0]*e2,b[1][1]+ua[1]*e2)]
                    else:pts+=[a[2],b[1]]
                i=j
            if cut:
                r=[]
                for i,q in enumerate(pts):
                    a,b=sub(pts[i-1],q),sub(pts[(i+1)%len(pts)],q);la,lb=L(a),L(b);k=min(cut,la*.42,lb*.42)
                    if X((-a[0],-a[1]),b)<0 and dot(a,b)/la/lb>-.45:r+=[(q[0]+a[0]*k/la,q[1]+a[1]*k/la),(q[0]+b[0]*k/lb,q[1]+b[1]*k/lb)]
                    else:r.append(q)
                pts=r
            pts=[(round(x),round(y)) for x,y in pts];t.moveTo(pts[0]);[t.lineTo(q) for q in pts[1:]];t.closePath()
        G[n]=t.glyph()
    f.save(out)

src,out,W=sys.argv[1],sys.argv[2],int(sys.argv[3]);N,BEV=48,.034;font=out+'.ttf';square(src,font)
bpy.ops.wm.read_factory_settings(use_empty=True);s=bpy.context.scene;F=bpy.data.fonts.load(os.path.abspath(font))
def mat(n,**k):
    m=bpy.data.materials.new(n);m.use_nodes=True;b=m.node_tree.nodes['Principled BSDF']
    for a,v in k.items():b.inputs[a.replace('_',' ')].default_value=v
    return m
def text(n,ext,bev,off,z,m):
    c=bpy.data.curves.new(n,'FONT');c.body='開示レーダー';c.font=F;c.size=2;c.align_x='CENTER';c.align_y='CENTER';c.space_character=1.0
    c.extrude=ext;c.bevel_depth=bev;c.offset=off;c.resolution_u=20
    o=bpy.data.objects.new(n,c);o.location.z=z;s.collection.objects.link(o);c.materials.append(m);return o
steel=mat('steel',Base_Color=(.78,.86,.93,1),Metallic=1,Roughness=.2)
a=text('t',.07,0,0,.2,steel)
bpy.context.view_layer.update()
# 上の面の縁だけを平らに面取りする(切子)。文字機能の面取りは角で縁が波打つので使わない
me=bpy.data.meshes.new_from_object(a.evaluated_get(bpy.context.evaluated_depsgraph_get()));bm=bmesh.new();bm.from_mesh(me)
bmesh.ops.remove_doubles(bm,verts=bm.verts,dist=.0005);bmesh.ops.dissolve_limit(bm,angle_limit=.01,verts=bm.verts,edges=bm.edges)
top=max(v.co.z for v in bm.verts);cap=[e for e in bm.edges if all(abs(v.co.z-top)<1e-4 for v in e.verts) and len(e.link_faces)==2 and any(abs(f.normal.z)<.5 for f in e.link_faces)]
bmesh.ops.bevel(bm,geom=cap,offset=BEV,segments=1,affect='EDGES',clamp_overlap=False)
for f in bm.faces:f.smooth=False
bm.to_mesh(me);bm.free();b=bpy.data.objects.new('m',me);b.location=a.location;s.collection.objects.link(b);me.materials.clear();me.materials.append(steel);bpy.data.objects.remove(a);a=b;bpy.context.view_layer.update()
bb=[a.matrix_world@mathutils.Vector(v) for v in a.bound_box];x0,x1=min(v.x for v in bb),max(v.x for v in bb);y0,y1=min(v.y for v in bb),max(v.y for v in bb)
w=bpy.data.worlds.new('w');s.world=w;w.use_nodes=True;w.node_tree.nodes['Background'].inputs[0].default_value=(.01,.03,.05,1)
def box(loc,sx,sy,p,col):
    l=bpy.data.lights.new('b','AREA');l.shape='RECTANGLE';l.size=sx;l.size_y=sy;l.energy=p;l.color=col;q=bpy.data.objects.new('b',l);q.location=loc;q.rotation_euler=(-mathutils.Vector(loc)).to_track_quat('-Z','Y').to_euler();s.collection.objects.link(q)
# 正面の反射は上が明るく下が暗い一枚の幕、面取りの上側は白、下側と左右は水色
bpy.ops.mesh.primitive_plane_add(size=1,location=(0,0,14));g=bpy.context.object;g.scale=(40,40,1);m=bpy.data.materials.new('sky');m.use_nodes=True;t=m.node_tree;t.nodes.clear()
tc=t.nodes.new('ShaderNodeTexCoord');sp=t.nodes.new('ShaderNodeSeparateXYZ');r=t.nodes.new('ShaderNodeValToRGB');e=t.nodes.new('ShaderNodeEmission');o=t.nodes.new('ShaderNodeOutputMaterial')
t.links.new(tc.outputs['Generated'],sp.inputs[0]);t.links.new(sp.outputs[1],r.inputs[0]);t.links.new(r.outputs[0],e.inputs[0]);t.links.new(e.outputs[0],o.inputs[0]);cr=r.color_ramp
k=(y1-y0)/2/40
cr.elements[0].position=.5-k*1.0;cr.elements[0].color=(.16,.46,.62,1);cr.elements[1].position=.5+k*1.0;cr.elements[1].color=(1.25,1.28,1.3,1)
z=cr.elements.new(.5-k*.12);z.color=(.62,.84,.95,1);z=cr.elements.new(.5+k*.02);z.color=(1.0,1.05,1.1,1)
g.data.materials.append(m);g.visible_camera=False
box((0,9,5),18,3,900,(1,1,1));box((0,-9,4),18,3,520,(.12,.62,1));box((-11,1,4),3,8,260,(.5,.85,1));box((11,1,4),3,8,260,(.2,.7,1))
c=bpy.data.cameras.new('c');c.type='ORTHO';pad=.12;c.ortho_scale=(x1-x0)+2*pad;co=bpy.data.objects.new('c',c);co.location=((x0+x1)/2,(y0+y1)/2,10);s.collection.objects.link(co);s.camera=co
s.render.engine='CYCLES';s.render.film_transparent=True;s.render.resolution_x=W;s.render.resolution_y=round(W*((y1-y0)+2*pad)/c.ortho_scale);y=s.cycles;y.samples=N;y.use_denoising=True;y.max_bounces=5
s.render.threads_mode='FIXED';s.render.threads=4;s.view_settings.view_transform='Standard';s.render.image_settings.color_mode='RGBA'
s.render.filepath=os.path.abspath(out);bpy.ops.render.render(write_still=True)
