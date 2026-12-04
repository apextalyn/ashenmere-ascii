"""Shared sizing, timing and preview operations for the desktop workspace."""
import math
from fractions import Fraction

from PIL import Image

from .studio_engine import Settings, Renderer, check_cancel, crop_rgb, grid_fits
from .studio_timing import rational

APP_NAME='Ashenmere ASCII'
QUICK_CANVASES={'Auto (sharp)':None,'Original size':None,'Square (720 × 720)':(720,720),'HD (1280 × 720)':(1280,720),'Full HD (1920 × 1080)':(1920,1080),'Portrait Full HD (1080 × 1920)':(1080,1920),'Custom':None}
TIMING_FIELDS=('fps','seconds','start')
def startup_settings(): return Settings().validate()
def auto_size(w,h,max_edge=1600):
    f=min(max_edge/max(w,h),math.sqrt(2_070_000/(w*h))); return max(64,round(w*f)),max(64,round(h*f))
def source_size(w,h):
    f=min(1.,4096/max(w,h),math.sqrt(8_847_360/(w*h)))
    return max(1,int(w*f)),max(1,int(h*f))

def sharp_size(w,h,columns,font_ratio=.7):
    scale=min(max(1.,columns*10/w),4096/max(w,h),math.sqrt(8_847_360/(w*h)))
    width=max(1,round(w*scale))
    height=max(1,min(8_847_360//width,round(h*scale)))
    size=width,height
    if grid_fits(*size,columns,font_ratio):
        return size
    # Keep the existing fit if even the minimum 8 × 8 cells cannot fit this aspect.
    ideal_rows=max(1,round(columns*font_ratio*h/w))
    if columns*ideal_rows*64>12_000_000:
        return size
    landscape=w>=h
    long,short=(w,h) if landscape else (h,w)
    # Allow at most the existing aspect error or a quarter percent.
    tolerance=max(.0025,abs(width*h/(height*w)-1))
    for edge in range(max(size)-1,0,-1):
        other=max(1,round(edge*short/long))
        candidate=(edge,other) if landscape else (other,edge)
        a,b=candidate
        if (a*b<=8_847_360 and abs(a*h/(b*w)-1)<=tolerance
                and grid_fits(a,b,columns,font_ratio)):
            return candidate
    return size

def source_timing(src):
    fps=None if src.variable_rate or src.animation is not None else min(120,max(1,rational(src.source_fps or 24)))
    minimum=Fraction(1,100) if isinstance(src.duration,Fraction) else .01
    return fps,min(3600,max(minimum,src.duration)) if src.duration else 5

def timing_number(value):
    return f'{value:.6f}'.rstrip('0').rstrip('.')

def source_description(src,w,h):
    size=f'{w} × {h} px'
    if src.image is not None: return size+' · Image'
    fps=timing_number(src.source_fps) if src.source_fps else 'Unknown'
    duration=f'{src.duration:.2f} s' if src.duration is not None else 'Unknown duration'
    if src.variable_rate: return f'{size} · {duration}\nVFR · {fps} FPS avg'
    label='Video' if src.is_video else 'Animation'
    if src.is_video and src.cfr_fps is None: label+=' (estimated timing)'
    return f'{size} · {duration}\n{fps} FPS · {label}'


class PreviewRenderer:
    render_key = render_cache = None

    def render_preview(self,src,s,source_time,mode,zoom="Fit",viewport=None,cancel=lambda:False,matte='#18212b'):
        rgb=src.frame(source_time,cancel=cancel,preview=True)
        check_cancel(cancel)
        if mode=='Original':
            im=Image.fromarray(crop_rgb(rgb,s.crop))
        else:
            if s!=self.render_key:
                self.render_cache=Renderer(s)
                self.render_key=s
            factor=min(1,viewport[0]/s.width,viewport[1]/s.height) if zoom=='Fit' and viewport else 1
            size=max(1,round(s.width*factor)),max(1,round(s.height*factor))
            im=self.render_cache.preview(rgb,size,cancel)
        check_cancel(cancel)
        if im.mode=='RGBA':
            bg=Image.new('RGB',im.size,matte); bg.paste(im,mask=im.getchannel('A')); im=bg
        if mode=='Compare':
            orig=Image.fromarray(crop_rgb(rgb,s.crop)); scale=(min if s.fit=='Contain' else max)(im.width/orig.width,im.height/orig.height); ox=(im.width-orig.width*scale)/2; oy=(im.height-orig.height*scale)/2
            left=orig.transform(im.size,Image.Transform.AFFINE,(1/scale,0,-ox/scale,0,1/scale,-oy/scale),resample=Image.Resampling.BILINEAR); left.paste(im.crop((im.width//2,0,im.width,im.height)),(im.width//2,0)); im=left
        if zoom=='Fit' and viewport: im.thumbnail(viewport,Image.Resampling.LANCZOS)
        elif zoom!='Fit':
            factor=2 if zoom=='200%' else 1
            if viewport:
                w,h=min(im.width,math.ceil((viewport[0]+12)/factor)),min(im.height,math.ceil((viewport[1]+12)/factor))
                x,y=(im.width-w)//2,(im.height-h)//2
                if (w,h)!=im.size: im=im.crop((x,y,x+w,y+h))
            if factor==2: im=im.resize((im.width*2,im.height*2),Image.Resampling.NEAREST)
        check_cancel(cancel)
        return im,rgb
