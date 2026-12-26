"""照明ごとの描画を、重みを付けて1枚に合成する(光のにじみ・階調・粒もここで付ける)"""
import bpy,numpy as np,sys,os
from PIL import Image
O=os.path.dirname(os.path.abspath(__file__))+'/out/'; kind,out=sys.argv[1],sys.argv[2]; P={'pc':'l','sp':'p'}[kind]
def load(k):
    im=bpy.data.images.load(f'{O}{P}_{k}.exr'); w,h=im.size; a=np.empty(w*h*im.channels,'f'); im.pixels.foreach_get(a); return a.reshape(h,w,-1)[::-1,:,:3].mean(2)
# 主役=奥へ向かう枠の光(奥ほど強い) / 補助=天井の弱い面 / 輪郭=ガラスの外から柱の縁
WT={'pc':[.10,.20,.34,.46,.60,.74,.88,1.0],'sp':[.12,.2,.3,.42,.55,.7,.85,1.0]}[kind]
have=[k for k in range(11) if os.path.exists(f'{O}{P}_{k}.exr')]; print('layers',have)
L=load('mix') if len(have)<11 else sum(load(k)*({8:.0,9:.55,10:.5}.get(k) if k>7 else WT[k]) for k in have)
def blur(a,s):
    n=int(s*3); x=np.exp(-.5*(np.arange(-n,n+1)/s)**2); x/=x.sum(); H,W=a.shape
    f=lambda b,m:np.fft.irfft(np.fft.rfft(np.pad(b,((0,0),(n,n)),'edge'),b.shape[1]+4*n)*np.fft.rfft(x,b.shape[1]+4*n),b.shape[1]+4*n)[:,2*n:2*n+b.shape[1]]
    return f(f(a,0).T,0).T
# 現像: 周辺を落として視線を奥へ集め、床の映り込みを起こす
H,W=L.shape; yy,xx=np.mgrid[0:H,0:W]; u=np.abs(xx/W-.5)*2; v=yy/H
sm=lambda e0,e1,z:(lambda q:q*q*(3-2*q))(np.clip((z-e0)/(e1-e0),0,1))
edge={'pc':.50,'sp':.72}[kind]; L=L*(1-.93*sm(edge,1.0,u))*(1-.72*sm(.24,.0,v))
L=L*(1+2.1*sm({'pc':.655,'sp':.71}[kind],{'pc':.80,'sp':.84}[kind],v)*np.exp(-L*1.2))
hi=np.minimum(np.maximum(L-.9,0),6); L=L+.05*blur(hi,3)+.035*blur(hi,14)+.02*blur(hi,48)
x=1-np.exp(-L*1.15); x=np.clip(x,0,1)**(1/2.2); x=np.clip((x-.012)/.988,0,1)
rng=np.random.default_rng(3); x=x+rng.normal(0,.0055,x.shape)*(1-x)
cool=np.stack([x*.965+.0,x*.985+.002,x*1.0+.006],2)
Image.fromarray((np.clip(cool,0,1)*255+.5).astype('uint8')).save(out,quality=86,method=6); print(os.path.getsize(out)//1024,'KB')
