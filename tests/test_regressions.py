"""Regression tests for the release simplification and export fixes."""
import tempfile, unittest
from dataclasses import replace
from pathlib import Path
from fractions import Fraction
from unittest.mock import patch
import numpy as np
from PIL import Image
from ashenmere_ascii.studio_engine import Settings, Source, Renderer, export, export_plan, frame_count, frame_index, gif_palette
from ashenmere_ascii.studio import startup_settings, auto_size
from .test_studio import fixture

class RegressionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.p=Path(self.tmp.name)
        self.s=replace(startup_settings(),width=320,height=160,seconds=.5,fps=10); self.media=fixture(self.p)
    def tearDown(self): self.tmp.cleanup()
    def test_exif_and_static_frames(self):
        p=self.p/'portrait.jpg'; im=Image.new('RGB',(100,60),'red'); exif=im.getexif(); exif[274]=6; im.save(p,exif=exif)
        src=Source(path=p); self.assertEqual(src.frame(0).shape[:2],(100,60)); self.assertEqual(frame_count(src,self.s),1); src.close()
        out=export(self.p/'still.gif','Media',p,self.s,'gif')
        with Image.open(out) as im: self.assertEqual(im.n_frames,1)
    def test_exact_selected_frame(self):
        src=Source(path=self.media); n=frame_count(src,self.s); idx=frame_index(.3,n,self.s.fps,self.s.loop); a=src.frame(.3,idx/n); r=Renderer(self.s)
        p=export(self.p/'frame.png','Media',self.media,self.s,'png',position=.3)
        with Image.open(p) as im: np.testing.assert_array_equal(np.asarray(im),np.asarray(r.render(a)))
        t=export(self.p/'frame.txt','Media',self.media,self.s,'txt',position=.3); self.assertEqual(t.read_text(),r.text(a)); src.close()
    def test_reverse_frame(self): self.assertEqual(frame_index(.6,5,10,'Ping-pong'),2)
    def test_gif_thin_strokes(self):
        s=replace(self.s,transparent=True); src=Source(path=self.media); a=Renderer(s).render(src.frame(0)); src.close(); alpha=np.asarray(a.getchannel('A')); p=gif_palette(a); p.save(self.p/'test.gif',transparency=255,optimize=False)
        with Image.open(self.p/'test.gif') as im: visible=np.asarray(im.convert('RGBA'))[:,:,3]>0
        self.assertGreaterEqual(visible.sum(),(alpha>=128).sum()); self.assertTrue(np.array_equal(visible,alpha>=32))
    def test_source_safety(self):
        p=self.p/'source.png'; Image.new('RGB',(100,100),'white').save(p); original=p.read_bytes()
        with self.assertRaisesRegex(ValueError,'overwrite'): export(p,'Media',p,self.s,'png')
        self.assertEqual(p.read_bytes(),original)
    def test_preflight(self):
        src=Source(path=fixture(self.p,count=55)); big=replace(startup_settings(),width=1920,height=1080)
        for fmt in ('gif','apng'):
            self.assertEqual(export_plan(src,big,fmt),(120,120))
            with patch('ashenmere_ascii.studio_animation.MAX_WORKING_BYTES',64 << 20):
                with self.assertRaisesRegex(ValueError,'memory'): export_plan(src,big,fmt)
        self.assertEqual(export_plan(src,big,'mp4'),(120,120)); self.assertEqual(export_plan(src,big,'png'),(120,1)); src.close()
    def test_auto_size(self): self.assertEqual(auto_size(300,500),(960,1600))
    def test_letterbox_invert(self):
        s=replace(self.s,invert=True,background='#abcdef'); a=np.asarray(Renderer(s).render(np.zeros((100,50,3),np.uint8))); np.testing.assert_array_equal(a[:,0:20],np.broadcast_to([171,205,239],a[:,0:20].shape))
    def test_static_input_stable(self):
        r=Renderer(self.s); src=Source(path=self.media); a=src.frame(0); src.close(); np.testing.assert_array_equal(np.asarray(r.render(a)),np.asarray(r.render(a.copy())))
    def test_natural_grid_resolution_independent(self):
        from tests.test_sharp_baseline import HistoricalRenderer
        a=np.random.default_rng(12).integers(0,256,(846,1310,3),dtype=np.uint8)
        s=replace(startup_settings(),width=800,height=516)
        r=HistoricalRenderer(s); q=HistoricalRenderer(replace(s,width=1600,height=1032))
        self.assertEqual((r.cols,r.rows),(200,90)); self.assertEqual((q.cols,q.rows),(200,90))
        self.assertEqual(r.text(a),q.text(a)); self.assertEqual(q.render(a).size,(1600,1032))
    def test_natural_keeps_rgb(self):
        from tests.test_sharp_baseline import HistoricalRenderer
        a=np.full((100,200,3),(120,80,35),np.uint8); r=HistoricalRenderer(replace(startup_settings(),width=400,height=200,color_lift=0))
        _,colors,active=r.cells(a); self.assertTrue(active.all()); np.testing.assert_array_equal(colors,np.broadcast_to([120,80,35],colors.shape))
    def test_natural_brightness_preserves_structure(self):
        from tests.test_sharp_baseline import HistoricalRenderer
        a=np.tile(np.array([[0,0,0],[40,20,10],[120,120,120],[255,200,50],[255,255,255]],np.uint8)[None,:,:],(50,20,1))
        s=replace(startup_settings(),width=400,height=200,columns=100)
        old=HistoricalRenderer(replace(s,color_lift=0)); new=HistoricalRenderer(s)
        oi,oc,oa=old.cells(a); ni,nc,na=new.cells(a)
        np.testing.assert_array_equal(oi,ni); np.testing.assert_array_equal(oa,na)
        self.assertTrue((nc>=oc).all()); self.assertGreater(nc.mean(),oc.mean())
        self.assertTrue(np.all(nc[oc==255]==255)); self.assertTrue(np.all(nc[oc==0]==0))
        self.assertTrue(np.all(np.abs(nc[0,1]/nc[0,1,0]-oc[0,1]/oc[0,1,0])<.02))
    def test_natural_standard_atlas_coverage(self):
        for ratio in (.5,.7):
            r=Renderer(replace(startup_settings(),width=1400,height=1120,font_ratio=ratio))
            self.assertAlmostEqual(float(r.coverage[1:].mean()),.15,delta=.02)
            self.assertFalse(r.masks[0].any())
            self.assertEqual(r.rows,80 if ratio==.5 else 112)
    def test_natural_custom_ramp_untouched(self):
        s=replace(startup_settings(),width=400,height=200,custom=' .@')
        r=Renderer(s); q=Renderer(replace(s,ramp='Classic'))
        np.testing.assert_array_equal(r.masks,q.masks)
    def test_natural_threshold_and_alpha(self):
        a=np.zeros((100,200,3),np.uint8); a[:,100:]=(30,30,30)
        s=replace(startup_settings(),width=400,height=200,luminance=31,transparent=True)
        self.assertFalse(np.asarray(Renderer(s).render(a))[:,:,3].any())
        r=Renderer(replace(s,luminance=1)); alpha=np.asarray(r.render(a))[:,:,3]; self.assertFalse(alpha[:,:195].any()); self.assertGreater(alpha[:,205:].max(),0)
    def test_natural_ordered_ramp(self):
        from tests.test_sharp_baseline import HistoricalRenderer
        a=np.repeat(np.arange(256,dtype=np.uint8)[None,:,None],3,axis=2); a=np.repeat(a,128,axis=0)
        r=HistoricalRenderer(replace(startup_settings(),width=512,height=256,columns=256)); ids,_,_=r.cells(a)
        self.assertTrue(np.all(np.diff(ids[0])>=0)); self.assertGreater(len(np.unique(ids)),50)
    def test_natural_png_txt_match(self):
        a=np.random.default_rng(44).integers(0,256,(60,100,3),dtype=np.uint8); p=self.p/'input.png'; Image.fromarray(a).save(p)
        s=replace(startup_settings(),width=400,height=240,columns=80); r=Renderer(s)
        png=export(self.p/'natural.png','Media',p,s,'png'); txt=export(self.p/'natural.txt','Media',p,s,'txt')
        with Image.open(png) as im: np.testing.assert_array_equal(np.asarray(im),np.asarray(r.render(a)))
        self.assertEqual(txt.read_text(),r.text(a))
    def test_native_size_and_fps(self):
        from ashenmere_ascii.studio import source_size, source_timing
        self.assertEqual(source_size(640,640),(640,640)); self.assertEqual(source_size(3840,2160),(3840,2160))
        self.assertEqual(source_size(1,20),(1,20))
        src=Source(path=self.media); self.assertEqual(source_timing(src),(None,Fraction(4,5))); src.close()
        replace(self.s,width=3840,height=2160,fps=59.94006,seconds=600).validate()
    def test_mp4_audio_trim_and_silent(self):
        from fractions import Fraction
        import av
        from .test_cfr import decode_audio_pcm, make_video
        p=self.p/'audio.mp4'
        make_video(p,Fraction(20),40,audio=True)
        s=replace(self.s,start=.5,seconds=1.,fps=20)
        for name,settings,audio in [('sound',s,True),('silent',replace(s,keep_audio=False),False),('pingpong',replace(s,loop='Ping-pong'),False)]:
            out=export(self.p/(name+'.mp4'),'Media',p,settings,'mp4')
            with av.open(str(out)) as container:
                video=container.streams.video[0]
                self.assertEqual(video.codec_context.name,'h264')
                self.assertEqual(bool(container.streams.audio),audio)
                if audio:
                    self.assertEqual(container.streams.audio[0].codec_context.name,'aac')
                frames=sum(1 for _ in container.decode(video))
                self.assertEqual(frames,38 if name=='pingpong' else 20)
            if audio:
                pcm=decode_audio_pcm(out,0,1,sample_rate=48000)
                self.assertTrue(47000<=len(pcm)<=49000)
    def test_mp4_cancel_keeps_existing_file(self):
        p=self.p/'cancel.mp4'; p.write_bytes(b'original'); progress=[]
        with self.assertRaises(InterruptedError): export(p,'Media',self.media,self.s,'mp4',lambda a,b:progress.append(a),lambda:bool(progress))
        self.assertEqual(p.read_bytes(),b'original')
if __name__=='__main__': unittest.main()
