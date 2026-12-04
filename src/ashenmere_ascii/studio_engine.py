"""Decode media, render ASCII, and write exports."""
from dataclasses import dataclass, fields
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
import math, tempfile
import av
import cv2
import numpy as np
# Keep small image operations from oversubscribing the preview thread.
cv2.setNumThreads(2)
from PIL import Image, ImageDraw, ImageFont, ImageOps
from .studio_raster import compose
from .studio_natural import LinearRaster, TonePlan, Y, rank
from .studio_gpu import ExportCompositor, should_accelerate
from .studio_encoding import software_encoder, probe_hardware
from .studio_animation import PREVIEW_CACHE_BYTES, AnimationReader, canvas_budget, check_cancel, require_space, write_animation
from .studio_timing import AnimationTiming, Timing, cfr_metadata, frame_index, rational
from .studio_vfr import OutputClock, VideoReader, decode_lead, encode_audio, mux_mp4, video_clock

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
        if not (1<=self.width<=4096 and 1<=self.height<=4096 and self.width*self.height<=8_847_360 and (self.fps is None or 1<=self.fps<=120) and Fraction(1,100)<=self.seconds<=3600 and math.isfinite(self.start) and self.start>=0): raise ValueError('Invalid dimensions, FPS or time range.')
        if self.ramp not in RAMPS or self.color not in COLORS or self.fit not in ('Contain','Cover') or self.loop not in ('Repeat','Ping-pong'): raise ValueError('Invalid mode.')
        if not (-1<=self.brightness<=1 and .1<=self.contrast<=3 and .1<=self.gamma<=4 and 0<=self.saturation<=3 and 0<=self.sharpen<=2 and 0<=self.color_lift<=1): raise ValueError('Invalid tone settings.')
        if self.custom and (len(self.custom)>128 or len(set(self.custom))<2 or any(not c.isprintable() for c in self.custom)): raise ValueError('Custom ramp: 2–128 printable characters.')
        for c in (self.background,self.gradient_low,self.gradient_high):
            if len(c)!=7 or c[0]!='#': raise ValueError('Color must be #RRGGBB.')
            int(c[1:],16)
        if not (20<=self.columns<=400 and .35<=self.font_ratio<=1.0 and 0<=self.luminance<=255): raise ValueError('Columns: 20–400; font ratio: 0.35–1; luminance: 0–255.')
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
        self.kind=kind; self.path=Path(path) if path else None; self.duration=None; self.is_video=False; self.has_audio=False; self.image=None; self.original_size=None; self.source_fps=None; self.cfr_fps=None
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
                if cancel(): raise InterruptedError('Video scan cancelled.')
                probe=cfr_metadata(self.path,cancel)
                self.is_video=True; self.has_audio=probe.has_audio; self.nominal_fps=probe.nominal_fps; self.count=probe.count
                try:
                    if probe.clock is not None:
                        self.clock=probe.clock
                        self.cfr_fps=probe.cfr_fps
                        self.video_start=self.clock.origin
                        self.count=len(self.clock.pts)
                        self.source_fps=self.cfr_fps
                        self.duration=self.count/self.cfr_fps
                    else:
                        try: self.clock=video_clock(self.path,cancel)
                        except av.FFmpegError: self.clock=None
                        if self.clock is not None:
                            self.has_audio=self.clock.has_audio
                            self.cfr_fps=self.clock.constant_rate()
                            self.video_start=self.clock.origin
                            self.count=len(self.clock.pts)
                            self.duration=self.clock.duration
                            self.source_fps=self.cfr_fps or self.count/self.duration
                        else:
                            raise ValueError('Video timing is unavailable.')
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
        if self.is_video:
            if self.reader is None: self.reader=VideoReader(self.path,self.clock,self.cancel)
            idx=(min(self.count-1,max(0,math.floor(rational(t)*rational(self.source_fps))))
                 if self.cfr_fps is not None else self.clock.index_at(rational(t)))
            try: return self.reader.read(idx,cancel)
            except InterruptedError:
                self.reader.close(); self.reader=None
                raise
        raise ValueError('No media frame available.')
    def close(self):
        if self.animation is not None: self.animation.close(); self.animation=None
        if self.reader is not None: self.reader.close(); self.reader=None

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

def encode_video(tmp,s,r,timing,frame,progress,cancel,encoder,clock):
    w,h=s.width+s.width%2,s.height+s.height%2
    if cancel(): raise InterruptedError('Export cancelled.')
    last_rgb=None; padded=None
    try:
        with av.open(str(tmp),'w',format='nut',options={'avoid_negative_ts':'disabled'}) as container:
            stream=container.add_stream(encoder.codec,rate=timing.fps.limit_denominator(1_000_000),options=dict(encoder.options))
            stream.width,stream.height,stream.pix_fmt=w,h,encoder.pix_fmt
            stream.time_base=stream.codec_context.time_base=clock.base
            if encoder.threads:
                stream.codec_context.thread_count=encoder.threads
            for j,i in enumerate(timing.order()):
                if cancel(): raise InterruptedError('Export cancelled.')
                rgb=frame(i)
                if rgb is not last_rgb:
                    im=r.render(rgb); im=flatten(im) if im.mode=='RGBA' else im
                    padded=cv2.copyMakeBorder(np.asarray(im),0,h-s.height,0,w-s.width,cv2.BORDER_CONSTANT)
                    last_rgb=rgb
                video_frame=av.VideoFrame.from_ndarray(padded,format='rgb24')
                video_frame.pts=clock.edges[j]
                video_frame.time_base=clock.base
                for packet in stream.encode(video_frame):
                    container.mux(packet)
                progress(j+1,timing.length)
            if cancel(): raise InterruptedError('Export cancelled.')
            for packet in stream.encode():
                container.mux(packet)
    except InterruptedError:
        raise
    except (av.FFmpegError,OSError,ValueError) as exc:
        if cancel(): raise InterruptedError('Export cancelled.') from None
        raise ValueError(f'Video encoding failed: {exc}') from exc
    if not tmp.exists() or tmp.stat().st_size<100: raise ValueError('MP4 encoding failed.')
    return decode_lead(tmp,clock,cancel)

def encode_mp4(tmp,src,s,r,timing,frame,progress,cancel,status=lambda msg:None):
    clock=OutputClock(timing)
    target=tmp.with_name('video.nut')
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
    except (ValueError,OSError,av.FFmpegError):
        if cancel(): raise InterruptedError('Export cancelled.') from None
        if encoder.codec=='libx264': raise
        status('Hardware encoding failed · restarting on CPU')
        if cancel(): raise InterruptedError('Export cancelled.')
        target.unlink(missing_ok=True); progress(0,timing.length)
        encoder=software_encoder()
        lead=encode_video(target,s,r,timing,frame,progress,cancel,encoder,clock)
    audio=None
    if s.keep_audio and src.is_video and src.has_audio and timing.loop!='Ping-pong':
        status('Adding source audio…')
        if cancel(): raise InterruptedError('Export cancelled.')
        cut_start=(src.video_start or Fraction(0))+timing.start
        audio=encode_audio(src.path,tmp.with_name('audio.m4a'),cut_start,timing.duration,cancel)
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
        if fmt=='mp4' and src.is_video and should_accelerate(s,timing):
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




