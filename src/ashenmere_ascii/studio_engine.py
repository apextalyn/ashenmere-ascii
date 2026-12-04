"""Decode media, render ASCII, and write exports."""
from dataclasses import dataclass, fields
from contextlib import nullcontext
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
import math, tempfile, subprocess, time
import imageio_ffmpeg
from av import FFmpegError
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps
from .studio_raster import compose
from .studio_natural import LinearRaster, TonePlan, Y, rank
from .studio_gpu import ExportCompositor, should_accelerate
from .studio_encoding import software_encoder, probe_hardware, stop_process
from .studio_animation import PREVIEW_CACHE_BYTES, AnimationReader, canvas_budget, check_cancel, require_space, write_animation
from .studio_timing import AnimationTiming, Timing, cfr_metadata, ffmpeg_time, frame_index as frame_index, rational
from .studio_vfr import OutputClock, VideoReader, cancellable_pipe, decode_lead, mux_mp4, timed_pipe, video_clock

# Keep small image operations from oversubscribing the preview thread.
cv2.setNumThreads(2)

RAMPS = {'Detailed': " .`^\",:;Il!i><~+_-?][}{1)(|\\/tfjrxnuvczXYUJCLQ0OZmwqpdbkhao*#MW&8%B@$", 'Classic': ' .:-=+*#%@', 'Binary': ' 01', 'Blocks': ' ░▒▓█', 'Minimal': ' .+o#@', 'Fine lines': ' .`:,;-_=+|/\\()[]<>x*#%@', 'Dots': ' .:oO@', 'Dense': ' .,:;irsXA253hMHGS#9B&@'}
# Standard Natural character order, checked against public Cascii defaults.
# SPDX-SnippetBegin
# SPDX-SnippetCopyrightText: 2025 cascii contributors
# SPDX-License-Identifier: MIT
NATURAL_RAMP = " .'`^,:;Il!i><~+_-?][}{1)(|/tfjrxnuvczXYUJCLQ0OZmwqpdbkhao*#MW&8%B@$"
# SPDX-SnippetEnd
DEFAULT_COLOR_LIFT = .12
COLORS = ('Original','White','Cyan','Amber','Green','Pink','Ice','Gradient')
def grid_geometry(width,height,columns,font_ratio):
    rows=max(1,round(columns*font_ratio*height/width))
    return rows,max(8,math.ceil(width/columns)),max(8,math.ceil(height/rows))


def grid_fits(width,height,columns,font_ratio):
    rows,cw,ch=grid_geometry(width,height,columns,font_ratio)
    return columns*rows<=250_000 and columns*rows*cw*ch<=12_000_000


@dataclass
class Settings:
    width:int=1440; height:int=720; fps:float|Fraction|None=24.; seconds:float|Fraction=5; start:float|Fraction=0
    keep_audio:bool=True
    hardware_encode:bool=False
    ramp:str='Detailed'; custom:str=''; color:str='Original'; background:str='#000000'
    brightness:float=0; contrast:float=1.; gamma:float=1.; saturation:float=1.; sharpen:float=0.
    invert:bool=False; transparent:bool=False; fit:str='Contain'; loop:str='Repeat'
    columns:int=200; font_ratio:float=.7; luminance:int=1; crop:str=''
    # Internal calibration and compatibility with previously saved Natural projects.
    font:str=''; color_lift:float=DEFAULT_COLOR_LIFT; gradient_low:str='#2544b8'; gradient_high:str='#b9f6ff'
    def validate(self):
        for name, val in (('width', self.width), ('height', self.height),
                          ('columns', self.columns), ('luminance', self.luminance)):
            if isinstance(val, bool) or not isinstance(val, int):
                raise TypeError(f'{name} must be an integer.')
        for name, val in (('fps', self.fps), ('seconds', self.seconds), ('start', self.start),
                          ('brightness', self.brightness), ('contrast', self.contrast),
                          ('gamma', self.gamma), ('saturation', self.saturation),
                          ('sharpen', self.sharpen), ('color_lift', self.color_lift),
                          ('font_ratio', self.font_ratio)):
            if name == 'fps' and val is None:
                continue
            if isinstance(val, bool):
                raise TypeError(f'{name} must be a number.')
        if not 1 <= self.width <= 4096:
            raise ValueError('Width must be between 1 and 4096.')
        if not 1 <= self.height <= 4096:
            raise ValueError('Height must be between 1 and 4096.')
        if not self.width * self.height <= 8_847_360:
            raise ValueError('Canvas exceeds the 8,847,360 px limit.')
        if self.fps is not None and not 1 <= self.fps <= 120:
            raise ValueError('FPS must be between 1 and 120.')
        if not Fraction(1, 100) <= self.seconds <= 3600:
            raise ValueError('Duration must be between 0.01 and 3600 seconds.')
        if not (math.isfinite(self.start) and self.start >= 0):
            raise ValueError('Start time must be 0 or greater.')
        if self.ramp not in RAMPS:
            raise ValueError('Unknown character ramp.')
        if self.color not in COLORS:
            raise ValueError('Unknown color mode.')
        if self.fit not in ('Contain', 'Cover'):
            raise ValueError('Framing must be Contain or Cover.')
        if self.loop not in ('Repeat', 'Ping-pong'):
            raise ValueError('Loop mode must be Repeat or Ping-pong.')
        if not -1 <= self.brightness <= 1:
            raise ValueError('Brightness must be between -1 and 1.')
        if not .1 <= self.contrast <= 3:
            raise ValueError('Contrast must be between 0.1 and 3.')
        if not .1 <= self.gamma <= 4:
            raise ValueError('Gamma must be between 0.1 and 4.')
        if not 0 <= self.saturation <= 3:
            raise ValueError('Saturation must be between 0 and 3.')
        if not 0 <= self.sharpen <= 2:
            raise ValueError('Sharpness must be between 0 and 2.')
        if not 0 <= self.color_lift <= 1:
            raise ValueError('Color lift must be between 0 and 1.')
        if self.custom and (len(self.custom) > 128 or len(set(self.custom)) < 2 or any(not c.isprintable() for c in self.custom)):
            raise ValueError('Custom ramp: 2–128 printable characters.')
        for label, c in (('Background color', self.background),
                         ('Gradient low color', self.gradient_low),
                         ('Gradient high color', self.gradient_high)):
            if not isinstance(c, str):
                raise TypeError(f'{label} must be a string.')
            if len(c) != 7 or c[0] != '#' or any(ch not in '0123456789abcdefABCDEF' for ch in c[1:]):
                raise ValueError(f'{label} must be #RRGGBB.')
        if not 20 <= self.columns <= 400:
            raise ValueError('Columns must be between 20 and 400.')
        if not .35 <= self.font_ratio <= 1.0:
            raise ValueError('Font ratio must be between 0.35 and 1.')
        if not 0 <= self.luminance <= 255:
            raise ValueError('Luminance must be between 0 and 255.')
        if not grid_fits(self.width,self.height,self.columns,self.font_ratio):
            suggested=next((c for c in range(self.columns-1,19,-1)
                            if grid_fits(self.width,self.height,c,self.font_ratio)),None)
            solution=f'Try {suggested} columns or lower Font ratio.' if suggested else 'Lower Font ratio or crop to a wider aspect.'
            raise ValueError(f'{self.width} × {self.height}: character grid exceeds the rendering limit. '+solution)
        crop_bounds(self.crop)
        return self

def crop_bounds(value):
    if not value: return (0.,0.,1.,1.)
    try: x0,y0,x1,y1=map(float,value.split(','))
    except (ValueError,AttributeError): raise ValueError('Invalid crop rectangle.') from None
    if not (0<=x0<x1<=1 and 0<=y0<y1<=1): raise ValueError('Invalid crop rectangle.')
    return x0,y0,x1,y1

def crop_rgb(rgb,value):
    if not value: return rgb
    h,w=rgb.shape[:2]; x0,y0,x1,y1=crop_bounds(value)
    l=min(w-1,round(x0*w)); t=min(h-1,round(y0*h)); r=max(l+1,round(x1*w)); b=max(t+1,round(y1*h))
    return rgb[t:b,l:r]

def migrate_settings(data):
    allowed={f.name for f in fields(Settings)}
    clean={k:v for k,v in data.items() if k in allowed}
    notes=[]
    if data.get('video_quality','High (compatible)') != 'High (compatible)':
        notes.append('Legacy video quality replaced by compatible High (H.264 4:2:0).')
    if data.get('method','Natural')!='Natural':
        notes.append('Legacy rendering method replaced by Natural.')
        clean.setdefault('color_lift',DEFAULT_COLOR_LIFT)
    if any(data.get(k,v)!=v for k,v in {'zoom':1.,'offset_x':0.,'offset_y':0.,'glow':0.,'blur':0.}.items()):
        notes.append('Legacy framing, blur and glow are not supported; use Crop if needed.')
    return Settings(**clean).validate(),notes

def font_for(s,size):
    candidates=[s.font] if s.font else ['consola.ttf','DejaVuSansMono.ttf','LiberationMono-Regular.ttf','/System/Library/Fonts/Menlo.ttc']
    for f in candidates:
        try: return ImageFont.truetype(f,size)
        except OSError: pass
    raise ValueError('No monospaced font found.')

@lru_cache(maxsize=8)
def glyph_atlas(ramp,font_name,cw,ch,normalize):
    """Reuse identical immutable glyphs across frames and tone adjustments."""
    scale=3; aw,ah=cw*scale,ch*scale
    font=font_for(Settings(font=font_name),max(8,round(ah*.88)))
    advance=max(1,math.ceil(max(font.getlength(c) for c in ramp)))
    boxes=[font.getbbox(c,anchor='ls') for c in ramp if c!=' '] or [font.getbbox('M',anchor='ls')]
    top=min(b[1] for b in boxes); bottom=max(b[3] for b in boxes)
    # Fit a single common font box into every cell, retaining the same
    # baseline and side bearings. Do not stretch individual glyphs.
    box_h=max(1,bottom-top); masks=[]
    for c in ramp:
        mask=Image.new('L',(advance,box_h)); ImageDraw.Draw(mask).text((0,-top),c,font=font,fill=255,anchor='ls')
        factor=min(aw/advance,ah*.92/box_h); nw,nh=max(1,round(advance*factor)),max(1,round(box_h*factor))
        tile=Image.new('L',(aw,ah)); tile.paste(mask.resize((nw,nh),Image.Resampling.LANCZOS),((aw-nw)//2,(ah-nh)//2))
        masks.append(cv2.resize(np.asarray(tile),(cw,ch),interpolation=cv2.INTER_AREA))
    # Restore thin strokes lost during antialiasing, without changing
    # the character grid, solid ink or fully transparent pixels.
    masks=np.stack(masks)
    ink=255*np.power(masks.astype(np.float32)/255,.76)
    if normalize:
        # Font-dependent stroke coverage otherwise changes the apparent
        # luminance dramatically (e.g. a thin Windows font vs Linux).
        # Normalize the atlas as a whole, not each glyph: preserve the
        # ordered ramp, letter shapes, and variation in glyph density.
        # Bound the gain so unusual fonts are not excessively thickened.
        low,high=.7,2.
        for _ in range(12):
            gain=(low+high)/2
            coverage=np.minimum(ink[1:]*gain,255).mean()/255
            if coverage<.15: low=gain
            else: high=gain
        ink=np.minimum(ink*((low+high)/2),255)
    result=np.rint(ink).astype(np.uint8)
    result.setflags(write=False)
    return result

@lru_cache(maxsize=8)
def preview_atlas(ramp,font,cw,ch,normalize,width,height):
    atlas=glyph_atlas(ramp,font,cw,ch,normalize)
    return np.stack([cv2.resize(mask,(width,height),interpolation=cv2.INTER_AREA)
                     for mask in atlas])


@lru_cache(maxsize=8)
def tone_plan(ramp, font, cw, ch, normalize, gamma, luminance):
    return TonePlan(ramp,glyph_atlas(ramp,font,cw,ch,normalize),gamma,luminance)


@lru_cache(maxsize=2)
def linear_raster(ramp, font, cw, ch, normalize, preview_size, background):
    masks = (preview_atlas(ramp,font,cw,ch,normalize,*preview_size) if preview_size
             else glyph_atlas(ramp,font,cw,ch,normalize))
    return LinearRaster(masks,background)


class Renderer:
    def __init__(self,s,compositor=None):
        self.compositor=compositor
        self.s=s.validate(); self.ramp=s.custom or (NATURAL_RAMP if s.ramp=='Detailed' else RAMPS[s.ramp]); self.init_natural()
    def init_natural(self):
        # A logical character grid is independent of output resolution. The font
        # is rasterized separately, with high-resolution antialiasing per glyph.
        s=self.s
        self.cols=s.columns
        # The export atlas keeps an 8 px minimum before downsampling small outputs.
        self.rows,self.cw,self.ch=grid_geometry(s.width,s.height,s.columns,s.font_ratio)
        self.atlas_key=(self.ramp,s.font,self.cw,self.ch,s.ramp=='Detailed' and not s.custom)
        self.masks=glyph_atlas(*self.atlas_key)
        self.coverage=self.masks.mean(axis=(1,2))/255
        self.bg=np.array([int(s.background[i:i+2],16) for i in (1,3,5)],np.uint8)

    def prepare_cells(self,rgb):
        s=self.s; rgb=crop_rgb(rgb,s.crop); ih,iw=rgb.shape[:2]; cols,rows=self.cols,self.rows
        # Fit in physical output coordinates, then sample the logical grid.
        f=(min if s.fit=='Contain' else max)(s.width/iw,s.height/ih)
        w=max(1,round(iw*f*cols/s.width)); h=max(1,round(ih*f*rows/s.height))
        dx=round((cols-w)/2); dy=round((rows-h)/2)
        x0,y0=max(0,dx),max(0,dy); x1,y1=min(cols,dx+w),min(rows,dy+h)
        sampled=np.zeros((rows,cols,3),np.uint8); occupied=np.zeros((rows,cols),bool)
        if x1>x0 and y1>y0:
            if w*h<=4_000_000:
                a=cv2.resize(rgb,(w,h),interpolation=cv2.INTER_AREA if w<=iw and h<=ih else cv2.INTER_LINEAR)
                sampled[y0:y1,x0:x1]=a[y0-dy:y1-dy,x0-dx:x1-dx]
            else:
                mat=np.array([[iw/w,0,(x0-dx+.5)*iw/w-.5],[0,ih/h,(y0-dy+.5)*ih/h-.5]],np.float32)
                sampled[y0:y1,x0:x1]=cv2.warpAffine(rgb,mat,(x1-x0,y1-y0),flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP,borderMode=cv2.BORDER_REPLICATE)
            occupied[y0:y1,x0:x1]=True
        f=sampled.astype(np.float32)/255
        if s.sharpen: f=np.clip(f+s.sharpen*(f-cv2.GaussianBlur(f,(0,0),.65)),0,1)
        f=np.clip((f-.5)*s.contrast+.5+s.brightness,0,1)
        gray=cv2.cvtColor(f,cv2.COLOR_RGB2GRAY); f=np.clip(gray[:,:,None]+(f-gray[:,:,None])*s.saturation,0,1)
        if s.invert: f=1-f
        # Perceptual luma chooses a character by its rank in the supplied ramp,
        # not by the ink coverage of a tiny, resolution-dependent glyph mask.
        luma=f@Y
        density=np.power(np.clip(luma,0,1),s.gamma)
        ids=rank(density,len(self.ramp))
        active=occupied & (luma*255>=s.luminance) & (np.asarray(list(self.ramp))[ids]!=' ')
        return f,luma,density,ids,active

    def stock_colors(self,f,density):
        s=self.s
        tint={'White':(235,240,245),'Cyan':(89,221,247),'Amber':(255,182,88),'Green':(89,243,146),'Pink':(255,125,190),'Ice':(150,205,255)}
        if s.color=='Original':
            # A gentle peak-based tone curve lifts the midtones without
            # clipping highlights, whitening saturated colors or changing IDs.
            peak=f.max(axis=2,keepdims=True)
            gain=np.power(np.maximum(peak,1e-6),-s.color_lift)
            colors=np.rint(np.clip(f*gain,0,1)*255).astype(np.uint8)
        elif s.color=='Gradient':
            lo,hi=[np.array([int(c[i:i+2],16) for i in (1,3,5)]) for c in (s.gradient_low,s.gradient_high)]; colors=(lo+(hi-lo)*density[:,:,None]).astype(np.uint8)
        else: colors=np.broadcast_to(np.array(tint[s.color],np.uint8),f.shape)
        return colors

    def cells(self,rgb):
        f,luma,density,ids,active=self.prepare_cells(rgb)
        s=self.s
        if s.transparent:
            return ids,self.stock_colors(f,density),active
        palette=None if s.color=='Original' else self.stock_colors(f,density)
        plan=tone_plan(*self.atlas_key,s.gamma,s.luminance)
        ids,ink,active=plan.cells(f,luma,density,ids,active,self.bg,palette)
        if palette is None and s.color_lift != DEFAULT_COLOR_LIFT:
            # The calibrated reference already replaces the default lift.
            # Apply saved deviations to ink, keeping symbol choice independent.
            peak=np.maximum(f.max(axis=2,keepdims=True),1e-6)
            gain=np.power(peak,DEFAULT_COLOR_LIFT-s.color_lift)
            gain=np.minimum(gain,255/np.maximum(ink.max(axis=2,keepdims=True),1))
            ink=np.rint(ink*gain).astype(np.uint8)
        return ids,ink,active

    def paint(self,masks,ids,colors,active,background,transparent,size):
        if transparent:
            return compose(masks,ids,colors,active,background,True,size)
        preview_size=None if masks is self.masks else masks.shape[:0:-1]
        raster=linear_raster(*self.atlas_key,preview_size,tuple(background))
        return raster.compose(masks,ids,colors,active,size)
    def render(self,rgb):
        ids,colors,active=self.cells(rgb)
        return (self.compositor or self.paint)(self.masks,ids,colors,active,self.bg,self.s.transparent,(self.s.width,self.s.height))
    def preview(self,rgb,size,cancel):
        ids,colors,active=self.cells(rgb)
        check_cancel(cancel)
        if size==(self.s.width,self.s.height):
            return self.paint(self.masks,ids,colors,active,self.bg,self.s.transparent,size)
        cw=min(self.cw,math.ceil(size[0]/self.cols))
        ch=min(self.ch,math.ceil(size[1]/self.rows))
        masks=self.masks
        if (cw,ch)!=(self.cw,self.ch):
            masks=preview_atlas(self.ramp,self.s.font,self.cw,self.ch,
                                self.s.ramp=='Detailed' and not self.s.custom,cw,ch)
        return self.paint(masks,ids,colors,active,self.bg,self.s.transparent,size)

    def text(self,rgb):
        ids,_,active=self.cells(rgb); return '\n'.join(''.join(self.ramp[i] if a else ' ' for i,a in zip(row,ar)) for row,ar in zip(ids,active))

def flatten(im):
    rgba=im if im.mode=='RGBA' else im.convert('RGBA'); bg=Image.new('RGB',rgba.size); bg.paste(rgba,mask=rgba.getchannel('A')); return bg

def animation_rgb(im):
    rgb=flatten(im)
    rgb.thumbnail((1920,1920))
    return np.asarray(rgb)

class Source:
    def __init__(self,kind='Media',path=None,cancel=lambda:False):
        self.kind=kind; self.path=Path(path) if path else None; self.duration=None; self.cap=None; self.image=None; self.original_size=None; self.source_fps=None; self.cfr_fps=None
        self.clock=None; self.reader=None; self.animation=None; self.cancel=cancel; self.timing_cache=None
        if self.path:
            try:
                with Image.open(self.path) as im:
                    if getattr(im,'is_animated',False) or im.get_format_mimetype()=='image/apng':
                        self.animation=AnimationReader(self.path,im,cancel)
                        self.clock=self.animation.clock
                        self.count=len(self.clock.pts)
                        self.original_size=im.size
                        self.duration=self.clock.duration
                        self.cfr_fps=self.clock.constant_rate()
                        self.source_fps=self.cfr_fps or self.count/self.duration
                    else:
                        im=flatten(ImageOps.exif_transpose(im)); self.original_size=im.size; im.thumbnail((4096,4096)); self.image=np.asarray(im).copy()
            except InterruptedError:
                raise
            except (OSError, SyntaxError):
                if self.animation is not None:
                    self.close()
                    raise
                self.cap=cv2.VideoCapture(str(self.path)); fps=self.cap.get(cv2.CAP_PROP_FPS); count=self.cap.get(cv2.CAP_PROP_FRAME_COUNT)
                if not self.cap.isOpened(): self.close(); raise ValueError('Unsupported or unreadable media.')
                self.count=int(count) if math.isfinite(count) and count>0 else 0
                self.nominal_fps=fps if math.isfinite(fps) and fps>0 else 24.
                self.last_idx=-1; self.last=None
                try:
                    if cancel(): raise InterruptedError('Video scan cancelled.')
                    timing=cfr_metadata(self.path,self.count,fps,cancel) if self.count and fps>0 and math.isfinite(fps) else None
                    self.cfr_fps,self.video_start=timing or (None,None)
                    if timing is None:
                        try: self.clock=video_clock(self.path,cancel)
                        except FFmpegError: self.clock=None
                    if self.clock is not None:
                        self.cfr_fps=self.clock.constant_rate()
                        self.video_start=self.clock.origin
                        self.count=len(self.clock.pts)
                        self.duration=self.clock.duration
                        self.source_fps=self.cfr_fps or self.count/self.duration
                    else:
                        if not self.count: raise ValueError('Video timing is unavailable.')
                        self.source_fps=self.cfr_fps or self.nominal_fps
                        self.duration=self.count/rational(self.source_fps)
                except BaseException:
                    self.close()
                    raise
        else: raise ValueError('Open a media file. Procedural scenes were removed.')

    @property
    def variable_rate(self): return self.clock is not None and self.cfr_fps is None

    def frame(self,t,phase=0,*,cancel=None,preview=False):
        cancel=self.cancel if cancel is None else cancel
        check_cancel(cancel)
        if self.image is not None: return self.image
        if self.animation is not None:
            return self.animation.read(self.clock.index_at(rational(t)),animation_rgb,cancel,preview)
        if self.cap is not None:
            if self.clock is not None:
                if self.reader is None: self.reader=VideoReader(self.path,self.clock,self.cancel)
                try: return self.reader.read(self.clock.index_at(rational(t)),cancel)
                except InterruptedError:
                    self.reader.close(); self.reader=None
                    raise
            idx=min(self.count-1,max(0,math.floor(rational(t)*rational(self.source_fps))))
            if idx==self.last_idx and self.last is not None: return self.last
            if idx<=self.last_idx or idx-self.last_idx>12: self.cap.set(cv2.CAP_PROP_POS_FRAMES,idx); self.last_idx=idx-1
            self.last=None
            while self.last_idx<idx:
                check_cancel(cancel)
                ok,bgr=self.cap.read()
                if not ok: raise ValueError('Video decode failed.')
                self.last_idx+=1
            self.last=cv2.cvtColor(bgr,cv2.COLOR_BGR2RGB); return self.last
        raise ValueError('No media frame available.')
    def close(self):
        if self.animation is not None: self.animation.close(); self.animation=None
        if self.reader is not None: self.reader.close(); self.reader=None
        if self.cap is not None: self.cap.release(); self.cap=None

def plan_timing(src,s,preserve_vfr=True):
    fps=rational(s.fps) if s.fps is not None else min(120,max(1,rational(src.source_fps or 24)))
    start=rational(s.start)
    if src.image is not None: return Timing(fps,start,1,s.loop)
    duration=rational(s.seconds)
    if src.duration is not None: duration=min(duration,rational(src.duration)-start)
    if duration<=0: raise ValueError('Start is beyond source duration.')
    if s.fps is None and ((src.variable_rate and preserve_vfr) or src.animation is not None):
        return Timing.variable(src.clock,fps,start,duration,s.loop)
    return Timing(fps,start,math.ceil(duration*fps),s.loop,end=start+duration if src.animation is not None else None)

def frame_count(src,s):
    return plan_timing(src,s).count

def export_timing(src,s,fmt):
    timing=playback_timing(src,s,fmt)
    if fmt in ('gif','apng'):
        pixels=s.width*s.height
        rows,cw,ch=grid_geometry(s.width,s.height,s.columns,s.font_ratio)
        grid=s.columns*rows*cw*ch
        source_pixels=math.prod(src.original_size) if src.animation is not None else 0
        # A Tk preview can retain an independent decoder and image while exporting.
        canvas_budget(pixels, (PREVIEW_CACHE_BYTES if source_pixels else 0)+64*source_pixels+24*grid+16*pixels)
    return timing

def playback_timing(src,s,fmt):
    timing_fmt=fmt if fmt in ('gif','apng') else ''
    key=(s.fps,s.start,s.seconds,s.loop,timing_fmt)
    if src.timing_cache is None or src.timing_cache[0]!=key:
        timing=plan_timing(src,s,preserve_vfr=not timing_fmt)
        if timing_fmt:
            timing=AnimationTiming(timing,timing_fmt)
        src.timing_cache=key,timing
    return src.timing_cache[1]

def export_plan(src,s,fmt):
    timing=export_timing(src,s,fmt)
    return timing.count,1 if fmt in ('png','txt') else timing.length

def gif_palette(im):
    if im.mode!='RGBA': return im.convert('RGB').quantize(colors=256,dither=Image.Dither.NONE)
    # Binary alpha: preserve thin antialiased glyph strokes, exclude faint glow.
    alpha=np.asarray(im.getchannel('A')); visible=alpha>=32
    rgb=np.asarray(im.convert('RGB')).copy(); rgb[~visible]=0
    p=Image.fromarray(rgb).quantize(colors=255,dither=Image.Dither.NONE)
    p.paste(255,mask=Image.fromarray((~visible).astype(np.uint8)*255)); p.info['transparency']=255
    return p

def ffmpeg_process(args,log,exe=None,**kwargs):
    return subprocess.Popen([exe or imageio_ffmpeg.get_ffmpeg_exe(),'-hide_banner','-loglevel','error','-y',*args],stdout=subprocess.DEVNULL,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),**kwargs)

def ffmpeg_error_tail(log):
    log.seek(0, 2)
    log.seek(max(0, log.tell() - 8000))
    return log.read().decode('utf-8', 'replace')[-2000:].strip()


def wait_ffmpeg(proc,log,cancel):
    while proc.poll() is None:
        if cancel():
            stop_process(proc)
            break
        time.sleep(.05)
    if cancel(): raise InterruptedError('Export cancelled.')
    if proc.returncode:
        detail = ffmpeg_error_tail(log) or f'exit code {proc.returncode}'
        raise ValueError(f'FFmpeg failed: {detail}')


def encode_video(tmp,s,r,timing,frame,progress,cancel,encoder,clock=None):
    w,h=s.width+s.width%2,s.height+s.height%2
    if clock is not None:
        input_args=['-f','nut','-i','pipe:0','-fps_mode','passthrough','-enc_time_base',str(clock.base)]
        output_args=['-avoid_negative_ts','disabled','-f','nut']
    else:
        input_args=['-f','rawvideo','-pix_fmt','rgb24','-s',f'{w}x{h}','-r',str(timing.fps),'-i','pipe:0']
        output_args=['-movflags','+faststart']
    if cancel(): raise InterruptedError('Export cancelled.')
    with tempfile.TemporaryFile() as log:
        proc=ffmpeg_process([*input_args,'-an','-c:v',encoder.codec,*encoder.options,*output_args,str(tmp)],log,exe=encoder.exe,stdin=subprocess.PIPE)
        last_rgb=None; raw=None
        try:
            writer=timed_pipe(proc.stdin,w,h,timing.fps.limit_denominator(1_000_000),clock) if clock is not None else nullcontext()
            with cancellable_pipe(proc,cancel):
                with writer as write_timed:
                    for j,i in enumerate(timing.order()):
                        if cancel(): raise InterruptedError('Export cancelled.')
                        rgb=frame(i)
                        if rgb is not last_rgb:
                            im=r.render(rgb); im=flatten(im) if im.mode=='RGBA' else im
                            a=cv2.copyMakeBorder(np.asarray(im),0,h-s.height,0,w-s.width,cv2.BORDER_CONSTANT)
                            raw=a.tobytes(); last_rgb=rgb
                        if write_timed: write_timed(raw,j)
                        else: proc.stdin.write(raw)
                        progress(j+1,timing.length)
                proc.stdin.close(); wait_ffmpeg(proc,log,cancel)
        except BrokenPipeError:
            if cancel(): raise InterruptedError('Export cancelled.') from None
            stop_process(proc)
            if cancel(): raise InterruptedError('Export cancelled.') from None
            detail=ffmpeg_error_tail(log)
            message='FFmpeg closed the video pipe before receiving all frames.'
            raise ValueError(f'{message} {detail}' if detail else message) from None
        except FFmpegError as exc:
            if cancel(): raise InterruptedError('Export cancelled.') from None
            raise ValueError(f'Video encoding failed: {exc}') from exc
        except OSError:
            if cancel(): raise InterruptedError('Export cancelled.') from None
            raise
        finally:
            try: stop_process(proc)
            finally:
                if not proc.stdin.closed:
                    try: proc.stdin.close()
                    except OSError: pass
    if not tmp.exists() or tmp.stat().st_size<100: raise ValueError('MP4 encoding failed.')
    return decode_lead(tmp,clock,cancel) if clock is not None else None

def encode_mp4(tmp,src,s,r,timing,frame,progress,cancel,status=lambda msg:None):
    clock=OutputClock(timing) if timing.end is not None else None
    target=tmp.with_name('video.nut') if clock is not None else tmp
    encoder=software_encoder()
    if s.hardware_encode:
        status('Checking hardware video encoders…')
        encoder=probe_hardware(s.width+s.width%2,s.height+s.height%2,timing.fps,cancel) or encoder
        if encoder.codec=='libx264': status('Hardware unavailable · using CPU / libx264')
        else: status('Encoding with '+encoder.label)
    else: status('Encoding with '+encoder.label)
    try:
        lead=encode_video(target,s,r,timing,frame,progress,cancel,encoder,clock)
    except InterruptedError: raise
    except (ValueError,OSError,FFmpegError):
        if cancel(): raise InterruptedError('Export cancelled.') from None
        if encoder.codec=='libx264': raise
        status('Hardware encoding failed · restarting on CPU')
        if cancel(): raise InterruptedError('Export cancelled.')
        target.unlink(missing_ok=True); progress(0,timing.length)
        encoder=software_encoder()
        lead=encode_video(target,s,r,timing,frame,progress,cancel,encoder,clock)
    audio=None
    if s.keep_audio and src.cap is not None and timing.loop!='Ping-pong':
        seek=['-ss',ffmpeg_time(timing.start)]
        if src.video_start is not None:
            seek=['-seek_timestamp','1','-ss',ffmpeg_time(src.video_start+timing.start)]
        if clock is None or timing.clock.has_audio:
            status('Adding source audio…')
            if cancel(): raise InterruptedError('Export cancelled.')
            if clock is None:
                audio=tmp.with_name('with-audio.mp4')
                inputs=['-i',str(tmp),*seek,'-i',str(src.path),'-map','0:v:0','-map','1:a:0?','-c:v','copy']
            else:
                audio=tmp.with_name('audio.m4a')
                inputs=[*seek,'-i',str(src.path),'-map','0:a:0']
            time_base=['-movie_timescale','1000000'] if clock is not None else []
            with tempfile.TemporaryFile() as log:
                proc=ffmpeg_process([*inputs,'-c:a','aac','-b:a','192k','-t',ffmpeg_time(timing.duration),*time_base,'-movflags','+faststart',str(audio)],log)
                try: wait_ffmpeg(proc,log,cancel)
                finally:
                    stop_process(proc)
            if clock is None: audio.replace(tmp)
    if clock is not None:
        status('Writing video timestamps…')
        if src.animation is not None: require_space(tmp.parent, target.stat().st_size + (1 << 20))
        mux_mp4(target,audio,tmp,clock,lead,cancel)
    status('Encoded with '+encoder.label)

def export(path,kind,source_path,s,fmt,progress=lambda a,b:None,cancel=lambda:False,position=0.,status=lambda msg:None):
    s.validate(); path=Path(path); fmt=fmt.lower()
    if source_path and (path.resolve()==Path(source_path).resolve() or (path.exists() and Path(source_path).exists() and path.samefile(source_path))):
        raise ValueError('Output must not overwrite the source media.')
    if fmt not in ('png','txt','mp4','gif','apng'): raise ValueError('Unknown export format.')
    src=Source(kind,source_path,cancel=cancel)
    gpu=None
    def frame(i): return src.frame(timing.source_time(i))
    try:
        timing=export_timing(src,s,fmt)
        r=Renderer(s)
        if fmt=='mp4' and src.cap is not None and should_accelerate(s,timing):
            gpu=ExportCompositor(cancel,status,cpu=r.paint,frames=timing.length)
            r.compositor=gpu
        path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as td:
            tmp=Path(td)/('output.'+('png' if fmt=='apng' else fmt))
            if cancel(): raise InterruptedError('Export cancelled.')
            if fmt=='txt': tmp.write_text(r.text(frame(timing.index(position))),encoding='utf-8')
            elif fmt=='png': r.render(frame(timing.index(position))).save(tmp)
            elif fmt=='mp4':
                if src.animation is not None:
                    require_space(tmp.parent, 0)
                    def video_progress(done,total):
                        video=tmp.with_name('video.nut')
                        require_space(tmp.parent, video.stat().st_size if video.exists() else 0)
                        progress(done,total)
                else:
                    video_progress=progress
                encode_mp4(tmp,src,s,r,timing,frame,video_progress,cancel,status)
            elif fmt in ('gif','apng'):
                write_animation(tmp,fmt,timing,lambda i:r.render(frame(i)),s,gif_palette,progress,cancel)
            else: raise ValueError('Unknown export format.')
            if cancel(): raise InterruptedError('Export cancelled.')
            tmp.replace(path)
    finally:
        try:
            if gpu is not None: gpu.close()
        finally: src.close()
    return path




