"""Regressions for preview priority, automatic sizing and export cancellation."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
import tkinter as tk
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from ashenmere_ascii import studio_engine as engine
from ashenmere_ascii.studio import Studio, sharp_size
from ashenmere_ascii.studio_encoding import Encoder, probe_hardware
from ashenmere_ascii.studio_engine import Settings, Source, export
from .test_cfr import make_video
from .test_ui import close_studio
from .test_vfr import make_vfr


class ReliabilityTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name)
        self.source=self.folder/'still.png'
        Image.new('RGB',(32,32),'orange').save(self.source)
        self.target=self.folder/'existing.mp4'
        self.target.write_bytes(b'original')
        self.settings=Settings(width=640,height=480,columns=60,fps=20,seconds=.25)

    def assert_clean(self, before):
        self.assertEqual(self.target.read_bytes(),b'original')
        self.assertEqual(set(self.folder.iterdir()),before)

    def test_cutoff_for_blocked_cfr_hardware_and_cpu_retry(self):
        for mode in ('cpu','hardware','cancel-before-fallback','cancel-during-fallback'):
            with self.subTest(mode=mode):
                cancel,blocked=Event(),Event()
                attempts=[]
                errors=[]
                phases=[]
                before=set(self.folder.iterdir())
                hardware=Encoder('h264_nvenc','yuv420p',(),'NVIDIA NVENC')
                def fake_encode(tmp,s,r,timing,frame,progress,cancel_fn,encoder,clock):
                    attempts.append(encoder.codec)
                    if 'fallback' in mode and len(attempts)==1:
                        raise ValueError('Hardware encode failed')
                    blocked.set()
                    while not cancel_fn():
                        time.sleep(.01)
                    raise InterruptedError('Export cancelled.')

                def status(msg):
                    phases.append(msg)
                    if 'restarting' in msg and mode=='cancel-before-fallback':
                        cancel.set()
                        blocked.set()

                def work():
                    try:
                        export(self.target,'Media',self.source,replace(self.settings,hardware_encode=mode!='cpu'),
                               'mp4',cancel=cancel.is_set,status=status)
                    except Exception as exc:
                        errors.append(exc)

                with patch.object(engine,'encode_video',side_effect=fake_encode), patch.object(engine,'probe_hardware',return_value=hardware):
                    task=Thread(target=work)
                    task.start()
                    try:
                        self.assertTrue(blocked.wait(3),phases)
                        time.sleep(.08)
                        cancel.set()
                        task.join(1.5)
                        self.assertFalse(task.is_alive(),phases)
                        self.assertEqual(len(errors),1)
                        self.assertIsInstance(errors[0],InterruptedError)
                        self.assertEqual(len(attempts),2 if mode=='cancel-during-fallback' else 1)
                    finally:
                        cancel.set()
                        task.join(3)
                self.assert_clean(before)

    def test_cancel_real_nvenc_when_available(self):
        video=self.folder/'nvenc.mp4'
        make_video(video,20,12)
        encoder=probe_hardware(self.settings.width,self.settings.height,self.settings.fps)
        if encoder is None or encoder.codec!='h264_nvenc':
            self.skipTest('No working NVIDIA NVENC')
        cancel=Event()
        before=set(self.folder.iterdir())
        def progress(*_):
            cancel.set()
        with (patch.object(engine,'probe_hardware',return_value=encoder),
              self.assertRaises(InterruptedError)):
            export(self.target,'Media',video,replace(self.settings,hardware_encode=True),
                   'mp4',progress,cancel.is_set)
        self.assert_clean(before)

    def test_cancel_render_and_animation_writer(self):
        from .test_animation import source_file
        source,_=source_file(self.folder,'apng')
        render=engine.Renderer.render
        for fmt in ('gif','apng','mp4'):
            for phase in ('render','written'):
                cancel=Event()
                before=set(self.folder.iterdir())
                def rasterizer(renderer,rgb):
                    if phase=='render': cancel.set()
                    return render(renderer,rgb)
                def progress(*_):
                    if phase=='written': cancel.set()
                with (self.subTest(fmt=fmt,phase=phase), patch.object(engine.Renderer,'render',rasterizer),
                      self.assertRaises(InterruptedError)):
                    export(self.target,'Media',source,self.settings,fmt,progress,cancel.is_set)
                self.assert_clean(before)

    def test_cancel_during_audio_and_mux(self):
        cfr=self.folder/'sound.mp4'
        make_video(cfr,20,12,audio=True)
        audio_launched, cancel=Event(),Event()
        def fake_audio(source_path,output_path,start,duration,cancel_fn):
            audio_launched.set()
            while not cancel_fn():
                time.sleep(.01)
            raise InterruptedError('Export cancelled.')
        def cancel_when_audio():
            if audio_launched.wait(3): cancel.set()
        before=set(self.folder.iterdir())
        with patch.object(engine,'encode_audio',side_effect=fake_audio):
            monitor=Thread(target=cancel_when_audio)
            monitor.start()
            try:
                with self.assertRaises(InterruptedError):
                    export(self.target,'Media',cfr,self.settings,'mp4',cancel=cancel.is_set)
            finally: monitor.join(4)
        self.assertTrue(audio_launched.is_set())
        self.assert_clean(before)

        vfr=self.folder/'variable.mp4'
        make_vfr(vfr)
        checks=0
        muxing=False
        def status(value):
            nonlocal muxing
            muxing=value=='Writing video timestamps…'
        def during_mux():
            nonlocal checks
            if muxing: checks+=1
            return checks>=4
        before=set(self.folder.iterdir())
        with self.assertRaises(InterruptedError):
            export(self.target,'Media',vfr,replace(self.settings,fps=None,seconds=1),
                   'mp4',status=status,cancel=during_mux)
        self.assertEqual(checks,4)
        self.assert_clean(before)

    def open_studio(self):
        try: root=tk.Tk()
        except tk.TclError: self.skipTest('No graphical display')
        return Studio(root)

    def until(self, app, predicate):
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            app.root.update()
            if predicate(): return
            time.sleep(.008)
        self.fail(app.status.get())

    def test_close_while_child_is_blocked(self):
        app=self.open_studio()
        app.request_source('Media',str(self.source))
        self.until(app,lambda:app.source is not None)
        entered=Event()
        def fake_encode(tmp,s,r,timing,frame,progress,cancel_fn,encoder,clock):
            entered.set()
            while not cancel_fn():
                time.sleep(.01)
            raise InterruptedError('Export cancelled.')
        before=set(self.folder.iterdir())
        with (patch.object(engine,'encode_video',side_effect=fake_encode),
              patch('ashenmere_ascii.studio.filedialog.asksaveasfilename',return_value=str(self.target)),
              patch('ashenmere_ascii.studio.messagebox.askyesno',return_value=True)):
            app.start_export(override='mp4')
            self.until(app,entered.is_set)
            task=app.worker
            close_studio(app)
            self.assertFalse(task.is_alive())
            self.assertTrue(app.cancel.is_set())
        self.assert_clean(before)

    def test_auto_sharp_panoramas_small_canvases_and_tall_crop(self):
        for w,h,columns,ratio in [(300,500,200,.7),(4096,80,400,1),(1,1,20,.35),
                                  (4096,1,300,.7),(100,1000,160,.7),(100,1000,200,.4)]:
            a,b=sharp_size(w,h,columns,ratio)
            self.assertLessEqual(max(a,b),4096)
            self.assertLessEqual(abs(a*h-b*w),max(w,h))
            replace(self.settings,width=a,height=b,columns=columns,font_ratio=ratio).validate()
        self.assertEqual(sharp_size(2050,4096,400,.35),(1822,3640))
        replace(self.settings,width=1822,height=3640,columns=400,font_ratio=.35).validate()
        app=self.open_studio()
        self.addCleanup(close_studio,app)
        portrait=self.folder/'tall.png'
        Image.new('RGB',(100,1000),'white').save(portrait)
        app.request_source('Media',str(portrait))
        self.until(app,lambda:app.crop_frame is not None)
        self.assertEqual(app.vars['columns'].get(),'200')
        self.assertTrue(app.export_btn.instate(['disabled']))
        self.assertIn('Try 163 columns',app.warning.cget('text'))
        self.assertTrue(app.crop_btn.instate(['!disabled']))
        app.vars['columns'].set('163')
        self.until(app,lambda:app.export_btn.instate(['!disabled']))
        self.assertEqual((app.get_settings().width,app.get_settings().height),(410,4096))
        app.vars['columns'].set('200')
        app.set_crop('0,0,1,0.4')
        self.until(app,lambda:app.export_btn.instate(['!disabled']))
        self.assertEqual(app.get_settings().columns,200)
        self.assertEqual((app.get_settings().width,app.get_settings().height),(1024,4096))

    def test_latest_import_and_preview_supersede_running_requests(self):
        app=self.open_studio()
        self.addCleanup(close_studio,app)
        other=self.folder/'other.png'
        Image.new('RGB',(40,30),'blue').save(other)
        original=app.read_source
        started=Event()
        def read(kind,path,cancel):
            if path==str(self.source):
                started.set()
                for _ in range(100):
                    if cancel(): raise InterruptedError
                    time.sleep(.01)
            return original(kind,path,cancel)
        app.read_source=read
        app.request_source('Media',str(self.source))
        self.assertTrue(started.wait(1))
        app.request_source('Media',str(other))
        self.until(app,lambda:app.path==str(other) and app.photo is not None)
        np.testing.assert_array_equal(app.crop_frame[0,0],[0,0,255])

        original_preview=app.render_preview
        started.clear()
        abandoned=[]
        def preview(src,s,*args):
            if s.brightness==.1:
                started.set()
                cancel=args[-1]
                for _ in range(100):
                    if cancel():
                        abandoned.append(True)
                        raise InterruptedError
                    time.sleep(.01)
            return original_preview(src,s,*args)
        app.render_preview=preview
        app.vars['brightness'].set(.1)
        self.until(app,started.is_set)
        old=app.photo
        app.vars['brightness'].set(.2)
        app.vars['brightness'].set(.3)
        self.until(app,lambda:app.photo is not old and app.preview_job is None)
        self.assertEqual(abandoned,[True])
        self.assertEqual(app.render_key.brightness,.3)

    def test_animation_seek_cache_preserves_frames_and_limit(self):
        from .test_animation import source_file
        for fmt in ('gif','apng'):
            path,_=source_file(self.folder,fmt)
            src=Source(path=path)
            try:
                last=src.frame(src.clock.time_at(3),preview=True)
                for i in (2,1,0,2,3):
                    cached=src.frame(src.clock.time_at(i),preview=True)
                    exact=src.frame(src.clock.time_at(i))
                    np.testing.assert_array_equal(cached,exact)
                np.testing.assert_array_equal(last,src.frame(src.clock.time_at(3)))
                self.assertLessEqual(src.animation.preview_bytes,24*1024**2)
                self.assertLessEqual(len(src.animation.preview_cache),32)
            finally: src.close()
