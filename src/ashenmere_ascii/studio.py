"""Legacy Tk workspace."""
import time, threading, queue, dataclasses, math
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, colorchooser
from PIL import Image, ImageTk
from .studio_engine import Settings, Source, Renderer, export, COLORS, playback_timing, export_timing, crop_bounds, grid_geometry
from .session import read_project, write_project
from .studio_timing import rational

from .workspace import (
    APP_NAME, QUICK_CANVASES, TIMING_FIELDS, PreviewRenderer, auto_size,
    sharp_size, source_description, source_size, source_timing,
    startup_settings, timing_number,
)

BG='#10141c'; PANEL='#171d27'; FG='#e7edf5'; MUTED='#9daec1'; ACCENT='#70d9e8'

class Studio(PreviewRenderer):
    def __init__(self,root):
        self.root=root; root.title(APP_NAME); root.geometry('1100x790'); root.minsize(900,650); root.configure(bg=BG)
        style=ttk.Style(); style.theme_use('clam'); style.configure('.',background=PANEL,foreground=FG,fieldbackground='#222b38',font=('Segoe UI',9)); style.configure('TButton',padding=(9,6)); style.configure('Accent.TButton',background='#226777',foreground='#ffffff'); style.map('TButton',background=[('active','#344253')]); style.configure('TEntry',insertcolor=FG); style.configure('TCombobox',arrowcolor=FG); style.map('TCombobox',fieldbackground=[('readonly','#222b38')],foreground=[('readonly',FG)],selectbackground=[('readonly','#222b38')],selectforeground=[('readonly',FG)]); style.configure('TButton',bordercolor='#3d4b5c',lightcolor=PANEL,darkcolor=PANEL); style.configure('TEntry',bordercolor='#3d4b5c',lightcolor=PANEL,darkcolor=PANEL); style.configure('TCheckbutton',indicatorbackground='#293547'); style.configure('TScale',troughcolor='#26303e'); style.configure('TNotebook',background=BG,borderwidth=0); style.configure('TNotebook.Tab',padding=(8,8)); style.map('TNotebook.Tab',background=[('selected','#283748')]); style.configure('TProgressbar',background=ACCENT,troughcolor='#253140')
        root.option_add('*TCombobox*Listbox.background','#26303e'); root.option_add('*TCombobox*Listbox.foreground',FG)
        self.vars={}; self.settings=startup_settings(); self.source=None; self.path=None; self.kind='Media'; self.crop_frame=None; self.aspect=None; self.auto_canvas=True; self.executor=ThreadPoolExecutor(max_workers=1); self.preview_job=None; self.import_job=None; self.retired=[]; self.generation=0; self.last_request=None; self.render_cache=None; self.render_key=None; self.running=False; self.t0=time.monotonic(); self.position=0.; self.photo=None; self.dirty=True; self.messages=queue.Queue(); self.worker=None; self.cancel=threading.Event(); self.loading=False; self.source_label=tk.StringVar(value='No media selected'); self.source_info=tk.StringVar(value=''); self.status=tk.StringVar(value='Open an image, GIF or video to begin'); self.format=tk.StringVar(value='PNG'); self.quick_canvas=tk.StringVar(value='Auto (sharp)'); self.advanced=False; self.sync_job=None; self.preview_mode=tk.StringVar(value='ASCII'); self.preview_zoom=tk.StringVar(value='Fit')
        self.exact_timing={}
        self.closing=threading.Event()
        self.preview_cancel=threading.Event(); self.pending_import=None
        for f in dataclasses.fields(Settings):
            v=getattr(self.settings,f.name); var=(tk.BooleanVar if isinstance(v,bool) else tk.StringVar)(value=v); self.vars[f.name]=var
            var.trace_add('write',lambda *_,name=f.name:self.setting_changed(name))
        self.build(); self.format.trace_add('write',lambda *_:(self.changed(),self.refresh_output())); self.sync_quick(); self.refresh_output(); root.bind('<Control-o>',lambda e:self.open_media()); root.bind('<Control-s>',lambda e:self.save_project()); root.protocol('WM_DELETE_WINDOW',self.close); root.after(30,self.tick)
    def changed(self,*_):
        self.dirty=True; self.generation+=1; self.preview_cancel.set()
    def setting_changed(self,name):
        self.exact_timing.pop(name,None)
        self.changed()
        if hasattr(self,'quick_panel') and self.sync_job is None:
            self.sync_job=self.root.after_idle(self.sync_quick)
    def set_setting(self,name,value):
        if name=='fps' and value is None: self.vars[name].set('Source')
        elif name in TIMING_FIELDS and isinstance(value,Fraction):
            self.vars[name].set(timing_number(value))
            self.exact_timing[name]=value
        else: self.vars[name].set(value)
    def sync_quick(self):
        self.sync_job=None
        try:
            # Refit before validating the grid. The old dimensions may no longer
            # match the selected column count, ratio or cropped source.
            if self.auto_canvas and self.aspect and self.quick_canvas.get()=='Auto (sharp)':
                w,h=self.output_size()
                if (str(w),str(h))!=(self.vars['width'].get(),self.vars['height'].get()):
                    self.vars['width'].set(w); self.vars['height'].set(h)
            s=self.get_settings()
            if not self.auto_canvas and self.quick_canvas.get()!='Custom':
                self.quick_canvas.set(next((name for name,v in QUICK_CANVASES.items() if v==(s.width,s.height)),'Custom'))
        except (ValueError,tk.TclError):
            pass
        self.refresh_output()
    def quick_size(self):
        name=self.quick_canvas.get(); self.auto_canvas=name in ('Original size','Auto (sharp)'); v=QUICK_CANVASES.get(name)
        if self.auto_canvas and self.aspect:
            try: v=self.output_size()
            except (ValueError,tk.TclError): pass
        if v: self.vars['width'].set(v[0]); self.vars['height'].set(v[1])
        self.refresh_output()
    def toggle_advanced(self):
        self.advanced=not self.advanced
        if self.advanced: self.advanced_panel.pack(fill='x',pady=(6,0)); self.mode_button.configure(text='More settings  −')
        else: self.advanced_panel.pack_forget(); self.mode_button.configure(text='More settings  +')
    def reset_quick(self):
        self.auto_canvas=True; self.quick_canvas.set('Auto (sharp)'); s=startup_settings()
        if self.aspect:
            w,h=sharp_size(*self.aspect,s.columns,s.font_ratio); fps,seconds=source_timing(self.source); s=dataclasses.replace(s,width=w,height=h,seconds=seconds,fps=fps)
        self.apply(s,reset_position=False); self.status.set('Default quality restored · source unchanged')
    def get_settings(self):
        d={}
        for f in dataclasses.fields(Settings):
            v=self.vars[f.name].get()
            if f.name in TIMING_FIELDS:
                if f.name=='fps' and v.strip().casefold()=='source': d[f.name]=None
                elif f.name in self.exact_timing: d[f.name]=self.exact_timing[f.name]
                elif math.isfinite(float(v)): d[f.name]=rational(v)
                else: raise ValueError('Invalid FPS or time range.')
            else: d[f.name]=bool(v) if f.type is bool else int(v) if f.type is int else float(v) if f.type is float else str(v)
        return Settings(**d).validate()
    def apply(self,s,reset_position=True):
        for k,v in dataclasses.asdict(s).items(): self.set_setting(k,v)
        self.dirty=True
        if reset_position: self.position=0.; self.t0=time.monotonic()
    def button(self,parent,text,fn,**kwargs): return ttk.Button(parent,text=text,command=fn,**kwargs)
    def build(self):
        r=self.root; top=tk.Frame(r,bg=BG); top.pack(fill='x',padx=18,pady=(12,10)); tk.Label(top,text=APP_NAME,bg=BG,fg=FG,font=('Segoe UI',20,'bold')).pack(side='left'); tk.Label(top,text='LOCAL WORKSPACE',bg=BG,fg=ACCENT,font=('Segoe UI',9,'bold')).pack(side='left',padx=14)
        menu=tk.Menu(top,tearoff=0); menu.add_command(label='Open project…',command=self.open_project); menu.add_command(label='Save project…',command=self.save_project); ttk.Menubutton(top,text='Project',menu=menu).pack(side='right'); self.button(top,'Reset settings',self.reset_quick).pack(side='right',padx=6)
        tk.Label(r,textvariable=self.status,anchor='w',bg=BG,fg=MUTED).pack(side='bottom',fill='x',padx=18,pady=7); main=tk.Frame(r,bg=BG); main.pack(fill='both',expand=True,padx=18); sidebar=ttk.Frame(main,width=318); sidebar.pack(side='left',fill='y',padx=(0,10)); sidebar.pack_propagate(False)
        scroll=tk.Canvas(sidebar,bg=PANEL,highlightthickness=0,borderwidth=0); scroll.pack(side='left',fill='both',expand=True); sb=ttk.Scrollbar(sidebar,orient='vertical',command=scroll.yview); scroll.configure(yscrollcommand=sb.set)
        left=ttk.Frame(scroll,padding=12); window=scroll.create_window((0,0),window=left,anchor='nw')
        def resize_sidebar(*_):
            scroll.configure(scrollregion=scroll.bbox('all'))
            if left.winfo_reqheight()>scroll.winfo_height():
                if not sb.winfo_ismapped(): sb.pack(side='right',fill='y',before=scroll)
            elif sb.winfo_ismapped(): sb.pack_forget(); scroll.yview_moveto(0)
        left.bind('<Configure>',resize_sidebar); scroll.bind('<Configure>',lambda e:(scroll.itemconfigure(window,width=e.width),resize_sidebar()))
        self.sidebar_scroll=scroll
        def wheel(e):
            target=scroll.winfo_containing(e.x_root,e.y_root)
            if target and str(target).startswith(str(scroll)):
                scroll.yview_scroll(-1 if getattr(e,'num',0)==4 or getattr(e,'delta',0)>0 else 1,'units')
        for event in ('<MouseWheel>','<Button-4>','<Button-5>'): r.bind_all(event,wheel,add='+')

        ttk.Label(left,text='SOURCE',foreground=ACCENT).pack(anchor='w'); self.button(left,'Open image / video / GIF',self.open_media,style='Accent.TButton').pack(fill='x',pady=6); ttk.Label(left,textvariable=self.source_label,wraplength=258).pack(anchor='w'); ttk.Label(left,textvariable=self.source_info,foreground=MUTED,wraplength=258).pack(anchor='w',pady=(2,7))
        cropbar=ttk.Frame(left); cropbar.pack(fill='x'); self.crop_btn=self.button(cropbar,'Crop…',self.open_crop); self.crop_btn.pack(side='left',fill='x',expand=True); self.reset_crop_btn=self.button(cropbar,'Reset crop',lambda:self.set_crop('')); self.reset_crop_btn.pack(side='right',padx=(5,0))
        ttk.Separator(left).pack(fill='x',pady=(12,8))
        self.quick_panel=ttk.Frame(left); self.quick_panel.pack(fill='both',expand=True,pady=(9,0)); q=self.quick_panel
        ttk.Label(q,text='APPEARANCE',foreground=ACCENT).pack(anchor='w')
        self.grid_controls=ttk.Frame(q); self.grid_controls.pack(fill='x')
        for label,key in [('Columns','columns'),('Font ratio','font_ratio'),('Luminance (0–255)','luminance')]:
            row=ttk.Frame(self.grid_controls); row.pack(fill='x',pady=3); ttk.Label(row,text=label).pack(side='left'); ttk.Entry(row,textvariable=self.vars[key],width=8).pack(side='right')
        self.color_controls=ttk.Frame(q); self.color_controls.pack(fill='x'); self.combo(self.color_controls,'Characters','ramp',('Detailed','Classic','Fine lines','Binary','Blocks')); self.combo(self.color_controls,'Color','color',COLORS)
        self.slider(q,'Brightness','brightness',-.5,.5)
        self.slider(q,'Contrast','contrast',.3,2.5)
        ttk.Checkbutton(q,text='Transparent background',variable=self.vars['transparent']).pack(anchor='w',pady=(2,4))
        bg=ttk.Frame(q); bg.pack(fill='x',pady=3); ttk.Label(bg,text='Background').pack(side='left'); ttk.Button(bg,textvariable=self.vars['background'],command=self.pick_color).pack(side='right')
        self.mode_button=self.button(left,'More settings  +',self.toggle_advanced); self.mode_button.pack(fill='x',pady=(8,0))
        self.advanced_panel=ttk.Frame(left); a=self.advanced_panel
        for label,key,lo,hi in [('Gamma','gamma',.3,2.5),('Saturation','saturation',0,2.5),('Sharpness','sharpen',0,2)]: self.slider(a,label,key,lo,hi)
        ttk.Checkbutton(a,text='Invert image',variable=self.vars['invert']).pack(anchor='w'); self.entry(a,'Custom characters (optional)','custom'); self.combo(a,'Fit','fit',('Contain','Cover'))
        right=tk.Frame(main,bg=BG); right.pack(side='left',fill='both',expand=True); bar=ttk.Frame(right,padding=8); bar.pack(fill='x'); self.play=self.button(bar,'Play',self.toggle); self.play.pack(side='left'); self.restart_btn=self.button(bar,'Restart',self.restart); self.restart_btn.pack(side='left',padx=5); pv=ttk.Combobox(bar,textvariable=self.preview_mode,values=('ASCII','Original','Compare'),state='readonly',width=9); pv.pack(side='left',padx=5); pv.bind('<<ComboboxSelected>>',self.changed); pz=ttk.Combobox(bar,textvariable=self.preview_zoom,values=('Fit','100%','200%'),state='readonly',width=6); pz.pack(side='left'); pz.bind('<<ComboboxSelected>>',self.changed); self.meta=ttk.Label(bar,text=''); self.meta.pack(side='right'); self.canvas=tk.Canvas(right,bg='#080b10',highlightthickness=0); self.canvas.pack(fill='both',expand=True,pady=(6,0)); self.canvas.bind('<Configure>',self.changed); self.canvas.bind('<Double-Button-1>',lambda e:self.open_media() if not self.source else None)
        timeline=ttk.Frame(right,padding=8); self.timeline_row=timeline; timeline.pack(fill='x',pady=6); self.seek=tk.DoubleVar(value=0); self.timeline=ttk.Scale(timeline,from_=0,to=1,variable=self.seek,command=self.scrub); self.timeline.pack(side='left',fill='x',expand=True); self.clock=ttk.Label(timeline,text='0.00 s'); self.clock.pack(side='right',padx=8)
        out=ttk.Frame(right,padding=8); out.pack(fill='x'); self.output_panel=out
        ttk.Label(out,text='OUTPUT',foreground=ACCENT).pack(anchor='w'); line=ttk.Frame(out); line.pack(fill='x',pady=3)
        ttk.Label(line,text='Size').pack(side='left'); c=ttk.Combobox(line,textvariable=self.quick_canvas,values=tuple(QUICK_CANVASES),state='readonly',width=29); c.pack(side='left',padx=6); c.bind('<<ComboboxSelected>>',lambda e:self.quick_size())
        ttk.Label(line,text='Format').pack(side='left',padx=(8,0)); self.format_box=ttk.Combobox(line,textvariable=self.format,values=('PNG','TXT'),state='readonly',width=9); self.format_box.pack(side='left',padx=6)
        self.custom_size=ttk.Frame(out); ttk.Label(self.custom_size,text='Width × height').pack(side='left'); ttk.Entry(self.custom_size,textvariable=self.vars['width'],width=7).pack(side='left',padx=5); ttk.Entry(self.custom_size,textvariable=self.vars['height'],width=7).pack(side='left')
        self.timing=ttk.Frame(out); timing_fields=ttk.Frame(self.timing); timing_fields.pack(fill='x')
        for label,key in [('Start','start'),('Seconds','seconds'),('FPS','fps')]:
            ttk.Label(timing_fields,text=label).pack(side='left',padx=(0,3)); ttk.Entry(timing_fields,textvariable=self.vars[key],width=8 if key=='fps' else 7).pack(side='left',padx=(0,8))
        ttk.Combobox(timing_fields,textvariable=self.vars['loop'],values=('Repeat','Ping-pong'),state='readonly',width=10).pack(side='left')
        timing_info=ttk.Frame(self.timing); timing_info.pack(fill='x',pady=(3,0)); self.timing_summary=ttk.Label(timing_info,text='',foreground=MUTED,wraplength=370); self.timing_summary.pack(side='left',fill='x',expand=True); self.source_timing_btn=self.button(timing_info,'Use full source',self.use_source_timing); self.source_timing_btn.pack(side='right')
        self.audio_check=ttk.Checkbutton(out,text='Keep source audio',variable=self.vars['keep_audio'])
        self.hardware_check=ttk.Checkbutton(out,text='Hardware encoding (experimental)',variable=self.vars['hardware_encode'])
        self.warning=ttk.Label(out,text='',foreground='#e5b278',wraplength=560); self.warning.pack(anchor='w',pady=3)
        exportbar=ttk.Frame(out); exportbar.pack(fill='x'); self.export_btn=self.button(exportbar,'Export',self.start_export,style='Accent.TButton'); self.export_btn.pack(side='left'); self.copy_btn=self.button(exportbar,'Copy ASCII',self.copy_ascii); self.copy_btn.pack(side='left',padx=6); self.cancel_btn=self.button(exportbar,'Cancel',self.cancel.set); self.cancel_btn.state(['disabled']); self.progress=ttk.Progressbar(exportbar,mode='determinate'); self.progress.pack(side='right',fill='x',expand=True,padx=(12,0))
    def use_source_timing(self):
        if self.source is None or self.source.image is not None or self.import_job: return
        fps,seconds=source_timing(self.source)
        self.set_setting('start',0); self.set_setting('seconds',seconds); self.set_setting('fps',fps)
        self.vars['loop'].set('Repeat'); self.restart(); self.refresh_output()
    def refresh_output(self):
        if not hasattr(self,'export_btn'): return
        animated=self.source is not None and self.source.image is None; fmt=self.format.get().lower()
        if animated:
            if not self.timeline_row.winfo_manager(): self.timeline_row.pack(fill='x',before=self.output_panel,pady=6)
        else: self.timeline_row.pack_forget()
        for b in (self.play,self.restart_btn): b.state(['!disabled'] if animated else ['disabled'])
        if self.quick_canvas.get()=='Custom': self.custom_size.pack(fill='x',before=self.warning)
        else: self.custom_size.pack_forget()
        if animated and fmt not in ('png','txt'): self.timing.pack(fill='x',before=self.warning,pady=3)
        else: self.timing.pack_forget()
        if animated and fmt=='mp4' and self.source.is_video: self.audio_check.pack(anchor='w',before=self.warning)
        else: self.audio_check.pack_forget()
        if fmt=='mp4' and self.source:
            self.hardware_check.pack(anchor='w',before=self.warning)
        else: self.hardware_check.pack_forget()
        self.crop_btn.state(['!disabled'] if self.source and not self.import_job else ['disabled']); self.reset_crop_btn.state(['!disabled'] if self.source and self.vars['crop'].get() else ['disabled'])
        valid=False; msg=''; self.timing_summary.configure(text=''); self.source_timing_btn.state(['!disabled'] if animated and not self.import_job and not self.worker else ['disabled'])
        if self.source and not self.import_job:
            try:
                s=self.get_settings(); timing=export_timing(self.source,s,fmt); valid=True
                if animated and fmt not in ('png','txt'):
                    fps_note=' (custom)'
                    if self.source.variable_rate and s.fps is None:
                        fps_note=' (constant)'
                    elif not self.source.variable_rate and timing.fps==rational(self.source.source_fps):
                        fps_note=' (source estimate)' if self.source.is_video and self.source.cfr_fps is None else ' (source)'
                    rate='VFR (source)' if timing.clock is not None and self.source.variable_rate else f'{timing_number(timing.fps)} FPS{fps_note}'
                    self.timing_summary.configure(text=f'Output: {timing.duration:.2f} s · {rate} · {timing.length} frames')
                if fmt!='txt' and s.width/s.columns<8: msg=f'{s.width/s.columns:.1f} px/char: choose Auto (sharp) or fewer columns for crisp glyphs.'
                if s.transparent and fmt=='gif': msg='GIF uses hard transparency. APNG preserves soft edges.'
                if fmt=='gif' and timing.length<timing.source.length: msg+=' GIF timing uses 10 ms steps. Some short frames are omitted.'
                if s.transparent and fmt=='mp4': msg='MP4 has no transparency; background will be black.'
                if fmt=='mp4' and (s.width%2 or s.height%2): msg+=' MP4 pads odd dimensions by 1 px.'
                if fmt=='mp4' and s.keep_audio and s.loop=='Ping-pong': msg+=' Ping-pong exports without audio.'
                if self.quick_canvas.get()=='Original size' and self.cropped_aspect()!=(s.width,s.height): msg+=' Source exceeds the canvas limit; scaled down.'
            except (ValueError,tk.TclError) as e: msg=str(e)
        self.warning.configure(text=msg); self.export_btn.state(['!disabled'] if valid and not self.worker else ['disabled']); self.copy_btn.state(['!disabled'] if self.source and not self.worker and not self.import_job else ['disabled'])
    def entry(self,p,label,key):
        ttk.Label(p,text=label).pack(anchor='w'); ttk.Entry(p,textvariable=self.vars[key],width=25).pack(fill='x',pady=(1,4))
    def combo(self,p,label,key,values):
        ttk.Label(p,text=label).pack(anchor='w'); c=ttk.Combobox(p,textvariable=self.vars[key],values=values,state='readonly',width=23); c.pack(fill='x',pady=(1,4))
        if key=='ramp': c.bind('<<ComboboxSelected>>',lambda e:self.vars['custom'].set(''))
    def slider(self,p,label,key,a,b):
        row=ttk.Frame(p); row.pack(fill='x',pady=(3,0)); ttk.Label(row,text=label).pack(side='left'); value=ttk.Label(row,text=str(self.vars[key].get()),width=6); value.pack(side='right'); sl=ttk.Scale(p,from_=a,to=b,command=lambda x:self.vars[key].set(round(float(x),3))); sl.set(float(self.vars[key].get())); sl.pack(fill='x',pady=(1,4));
        def update(*_):
            try:
                f=float(self.vars[key].get()); value.configure(text=f'{f:.2f}');
                if a<=f<=b and abs(sl.get()-f)>.001:
                    sl.configure(command=''); sl.set(f); sl.configure(command=lambda x:self.vars[key].set(round(float(x),3)))
            except (ValueError,tk.TclError): pass
        self.vars[key].trace_add('write',update)
    def cropped_aspect(self):
        w,h=self.aspect; x0,y0,x1,y1=crop_bounds(self.vars['crop'].get())
        return max(1,round(w*x1)-round(w*x0)),max(1,round(h*y1)-round(h*y0))
    def set_crop(self,value):
        crop_bounds(value); self.vars['crop'].set(value)
        if self.auto_canvas: self.match_aspect()
        self.changed(); self.refresh_output()
    def open_crop(self):
        if self.crop_frame is None or self.import_job:
            self.status.set('Wait for the first source preview before cropping.'); return
        if self.running: self.toggle()
        win=tk.Toplevel(self.root); win.title('Crop source'); win.configure(bg=BG); win.transient(self.root)
        im=Image.fromarray(self.crop_frame); im.thumbnail((min(900,self.root.winfo_screenwidth()-100),min(650,self.root.winfo_screenheight()-180)),Image.Resampling.LANCZOS)
        w,h=im.size; photo=ImageTk.PhotoImage(im,master=win); can=tk.Canvas(win,width=w,height=h,highlightthickness=0,cursor='crosshair'); can.pack(padx=10,pady=10); can.create_image(0,0,anchor='nw',image=photo); can.photo=photo
        x0,y0,x1,y1=crop_bounds(self.vars['crop'].get()); rect=can.create_rectangle(x0*w,y0*h,x1*w,y1*h,outline=ACCENT,width=2); selection=[x0,y0,x1,y1]; start=[]
        def point(e): return min(1,max(0,e.x/w)),min(1,max(0,e.y/h))
        def press(e): start[:]=point(e)
        def drag(e):
            if not start: return
            x,y=point(e); selection[:]=[min(start[0],x),min(start[1],y),max(start[0],x),max(start[1],y)]; can.coords(rect,selection[0]*w,selection[1]*h,selection[2]*w,selection[3]*h)
        def apply_crop():
            if selection[2]-selection[0]<2/w or selection[3]-selection[1]<2/h: return
            self.set_crop(','.join(f'{v:.8f}' for v in selection)); win.destroy()
        can.bind('<Button-1>',press); can.bind('<B1-Motion>',drag); can.bind('<ButtonRelease-1>',drag)
        bar=ttk.Frame(win); bar.pack(fill='x',padx=10,pady=(0,10)); ttk.Label(bar,text='Drag a rectangle on the original image.').pack(side='left'); self.button(bar,'Apply crop',apply_crop,style='Accent.TButton').pack(side='right'); self.button(bar,'Cancel',win.destroy).pack(side='right',padx=5); win.grab_set()
    def output_size(self):
        if self.quick_canvas.get()=='Auto (sharp)':
            columns,ratio=int(self.vars['columns'].get()),float(self.vars['font_ratio'].get())
            if not (20<=columns<=400 and .35<=ratio<=1):
                raise ValueError('Columns: 20–400; font ratio: 0.35–1.')
            return sharp_size(*self.cropped_aspect(),columns,ratio)
        return source_size(*self.cropped_aspect())
    def match_aspect(self):
        self.auto_canvas=True
        if self.aspect:
            try: w,h=self.output_size()
            except (ValueError,tk.TclError): return
            self.vars['width'].set(w); self.vars['height'].set(h)
    def pick_color(self):
        c=colorchooser.askcolor(color=self.vars['background'].get(),parent=self.root)[1]
        if c: self.vars['background'].set(c)
    @staticmethod
    def read_source(kind,path,cancel):
        src=Source(kind,path,cancel=cancel)
        try:
            rgb=src.frame(0); h,w=rgb.shape[:2]
            return src,*(src.original_size or (w,h)),rgb
        except Exception: src.close(); raise
    def request_source(self,kind,path=None,settings=None,legacy_timing=False):
        info=(kind,path,settings,legacy_timing)
        if self.import_job:
            self.import_cancel.set()
            self.pending_import=info
            return
        self.running=False; self.play.configure(text='Play'); self.changed()
        self.status.set('Opening media…'); self.import_info=info
        self.import_cancel=threading.Event()
        self.import_job=self.executor.submit(self.read_source,kind,path,self.import_cancel.is_set)
        self.refresh_output()
    def set_source(self,kind,path=None,loaded=None):
        src,w,h,rgb=loaded if loaded is not None else self.read_source(kind,path,self.closing.is_set)
        if self.source:
            if self.preview_job: self.retired.append(self.source)
            else: self.source.close()
        self.source=src; self.aspect=(w,h); self.kind=kind; self.path=path; self.crop_frame=rgb; self.canvas.delete('all'); self.vars['crop'].set('')
        self.source_label.set(Path(path).name if path else kind+' · example'); self.source_info.set(source_description(src,w,h)); self.running=False; self.play.configure(text='Play'); self.restart(); self.generation+=1; self.last_request=None
        self.format_box.configure(values=('PNG','TXT') if src.image is not None else ('GIF','MP4','APNG','PNG','TXT')); self.format.set('PNG' if src.image is not None else 'MP4' if src.is_video else 'APNG' if src.animation.format=='PNG' else 'GIF')
        fps,seconds=source_timing(src); self.set_setting('start',0); self.set_setting('seconds',seconds); self.set_setting('fps',fps)
        if self.auto_canvas: self.match_aspect()
        if src.image is None and not src.is_video:
            try: s=self.get_settings()
            except ValueError: pass
            else:
                try: export_timing(src,s,self.format.get().lower())
                except ValueError: self.format.set('MP4')
        self.refresh_output(); self.status.set('Source loaded')
    def open_media(self):
        p=filedialog.askopenfilename(filetypes=[('Media','*.mp4 *.mov *.avi *.mkv *.webm *.png *.jpg *.jpeg *.gif *.webp *.bmp *.apng'),('All files','*')]);
        if p:
            try: self.request_source(self.kind,p)
            except Exception as e: messagebox.showerror('Import failed',str(e))
    def restart(self): self.position=0; self.t0=time.monotonic(); self.changed()
    def toggle(self): self.running=not self.running; self.t0=time.monotonic()-self.position; self.play.configure(text='Pause' if self.running else 'Play'); self.changed()
    def scrub(self,v):
        if self.loading: return
        if self.running: self.toggle()
        self.position=float(v); self.changed()
    def tick(self):
        if self.closing.is_set(): return
        try:
            if self.preview_job and self.preview_job.done():
                job=self.preview_job; self.preview_job=None
                try:
                    im,rgb=job.result()
                    if self.job_generation==self.generation:
                        self.crop_frame=rgb
                        self.photo=ImageTk.PhotoImage(im,master=self.root); self.canvas.delete('all'); self.canvas.create_image(self.canvas.winfo_width()//2,self.canvas.winfo_height()//2,image=self.photo)
                        self.meta.configure(text=(self.job_grid+' · ')+f'{self.job_size[0]} × {self.job_size[1]} px')
                except Exception as e:
                    if self.job_generation==self.generation: self.status.set(str(e))
            if not self.preview_job:
                for old in self.retired: old.close()
                self.retired.clear()
            if self.import_job and self.import_job.done():
                job=self.import_job; self.import_job=None; kind,path,settings,legacy_timing=self.import_info
                if self.pending_import is not None:
                    info,self.pending_import=self.pending_import,None
                    if not job.cancelled() and job.exception() is None: job.result()[0].close()
                    self.request_source(*info)
                    self.root.after(8,self.tick)
                    return
                try:
                    self.set_source(kind,path,job.result())
                    if settings is not None:
                        if legacy_timing and self.source.is_video and self.source.cfr_fps and settings.start==0:
                            nominal=self.source.nominal_fps
                            if (settings.fps==round(min(120,max(1,nominal)),6)
                                    and settings.seconds==min(3600,max(.01,self.source.count/nominal))):
                                fps,seconds=source_timing(self.source)
                                settings=dataclasses.replace(settings,fps=fps,seconds=seconds)
                        self.auto_canvas=False; self.quick_canvas.set('Custom'); self.apply(settings)
                except Exception as e: self.status.set('Import failed: '+str(e)); self.refresh_output()
            if self.source and not self.import_job:
                s=self.get_settings(); timing=playback_timing(self.source,s,self.format.get().lower()); loop=float(timing.duration)
                last_position=float(timing.offset(timing.length-1))
                if self.running: self.position=(time.monotonic()-self.t0)%loop
                else: self.position=min(self.position,last_position)
                i=timing.index(self.position); key=(self.generation,i,self.preview_mode.get(),self.preview_zoom.get())
                if not self.preview_job and key!=self.last_request:
                    self.last_request=key; self.job_generation=self.generation; self.job_size=(s.width,s.height)
                    self.job_grid=f'{s.columns} × {grid_geometry(s.width,s.height,s.columns,s.font_ratio)[0]} chars'
                    self.preview_cancel=threading.Event()
                    viewport=(max(1,self.canvas.winfo_width()-12),max(1,self.canvas.winfo_height()-12))
                    self.preview_job=self.executor.submit(self.render_preview,self.source,s,timing.source_time(i),
                        self.preview_mode.get(),self.preview_zoom.get(),viewport,self.preview_cancel.is_set)
                self.loading=True; self.timeline.configure(to=max(.001,last_position)); self.seek.set(self.position); self.loading=False; self.clock.configure(text=f'{self.position:.2f} / {loop:.2f} s')
            elif self.source is None and self.dirty:
                self.canvas.delete('all'); self.canvas.create_text(self.canvas.winfo_width()//2,self.canvas.winfo_height()//2-12,text='Open media to begin',fill=FG,font=('Segoe UI',20,'bold')); self.canvas.create_text(self.canvas.winfo_width()//2,self.canvas.winfo_height()//2+24,text='Image  ·  GIF  ·  Video',fill=MUTED,font=('Segoe UI',11)); self.dirty=False
        except (ValueError,OSError,tk.TclError) as e:
            if not self.worker: self.status.set(str(e))
        try:
            while True:
                typ,val=self.messages.get_nowait()
                if typ=='progress': self.progress['value']=val
                elif typ=='phase': self.status.set(val)
                else:
                    self.worker=None; self.cancel_btn.state(['disabled']); self.cancel_btn.pack_forget(); self.refresh_output(); self.progress['value']=100 if typ=='done' else 0
                    if typ=='copy': self.root.clipboard_clear(); self.root.clipboard_append(val); self.status.set('ASCII copied')
                    else: self.status.set(val)
                    if typ=='error': messagebox.showerror('Export failed',val)
        except queue.Empty: pass
        self.root.after(8 if self.preview_job or self.import_job or self.running else 16,self.tick)
    def save_project(self):
        if not self.source: return
        try:
            s=self.get_settings()
            p=filedialog.asksaveasfilename(defaultextension='.json',filetypes=[(f'{APP_NAME} project','*.json')])
            if p:
                write_project(p,self.kind,self.path,s,self.source)
                self.status.set('Project saved')
        except (OSError,ValueError,tk.TclError) as e: messagebox.showerror('Save failed',str(e))
    def open_project(self):
        p=filedialog.askopenfilename(filetypes=[(f'{APP_NAME} project','*.json')])
        if p:
            try:
                path,settings,legacy,notes=read_project(p)
                if notes and not messagebox.askokcancel('Project migration','\n'.join(notes)): return
                self.request_source('Media',path,settings,legacy_timing=legacy)
            except (OSError,ValueError,tk.TclError) as e: messagebox.showerror('Open failed',str(e))
    def copy_ascii(self): self.start_export(copy=True)
    def start_export(self,override=None,copy=False):
        if self.worker or not self.source or self.import_job: return
        try: s=self.get_settings()
        except Exception as e: messagebox.showerror('Settings',str(e)); return
        fmt='txt' if copy else override or self.format.get().lower()
        try:
            timing=playback_timing(self.source,s,self.format.get().lower()) if copy else export_timing(self.source,s,fmt)
        except ValueError as e: messagebox.showerror('Settings',str(e)); return
        position=self.position; self.running=False; self.play.configure(text='Play'); self.changed()
        if not copy:
            ext={'apng':'.png'}.get(fmt,'.'+fmt); p=filedialog.asksaveasfilename(initialfile='ascii'+ext,defaultextension=ext,filetypes=[(fmt.upper(),'*'+ext)])
            if not p: return
        kind,path=self.kind,self.path; self.cancel.clear(); self.export_btn.state(['disabled']); self.copy_btn.state(['disabled']); self.cancel_btn.state(['!disabled']); self.cancel_btn.pack(side='left'); self.progress['value']=0; self.status.set('Processing…')
        def work():
            try:
                if copy:
                    src=Source(kind,path,cancel=self.cancel.is_set)
                    try:
                        txt=Renderer(s).text(src.frame(timing.source_time(timing.index(position))))
                    finally: src.close()
                    self.messages.put(('cancel','Copy cancelled') if self.cancel.is_set() else ('copy',txt))
                else:
                    encoded=[]
                    def report(text):
                        if text.startswith('Encoded with '): encoded.append(text[len('Encoded with '):])
                        self.messages.put(('phase',text))
                    out=export(p,kind,path,s,fmt,lambda a,b:self.messages.put(('progress',100*a/b)),self.cancel.is_set,position=position,status=report)
                    suffix=' · '+encoded[-1] if encoded else ''
                    self.messages.put(('done',f'Saved {out.name} · {out.stat().st_size/1048576:.2f} MiB'+suffix))
            except InterruptedError: self.messages.put(('cancel','Export cancelled'))
            except Exception as e: self.messages.put(('error',str(e)))
        self.worker=threading.Thread(target=work,daemon=False); self.worker.start()
    def close(self):
        if self.closing.is_set(): return
        if self.worker and not messagebox.askyesno('Close','An export is running. Cancel and exit?'): return
        self.cancel.set(); self.closing.set(); self.preview_cancel.set()
        if self.import_job: self.import_cancel.set()
        self.executor.shutdown(wait=False,cancel_futures=True)
        self.status.set('Closing…')
        self.finish_close()

    def finish_close(self):
        if ((self.worker and self.worker.is_alive()) or (self.preview_job and not self.preview_job.done())
                or (self.import_job and not self.import_job.done())):
            self.root.after(20,self.finish_close)
            return
        if self.import_job and not self.import_job.cancelled() and self.import_job.exception() is None:
            self.import_job.result()[0].close()
        if self.source: self.source.close()
        for old in self.retired: old.close()
        self.root.destroy()
def main():
    root=tk.Tk(); Studio(root); root.mainloop()
