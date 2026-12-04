"""End-to-end tests using generated media."""
import json
import tempfile, unittest
from pathlib import Path
from dataclasses import replace
from unittest.mock import patch
import numpy as np, cv2
from PIL import Image
from ashenmere_ascii.session import read_project, write_project
from ashenmere_ascii.studio_engine import Settings, Source, Renderer, export, crop_rgb, migrate_settings


def fixture(folder, size=(160,80), count=8, delay=100):
    frames=[]
    for i in range(count):
        a=np.zeros((size[1],size[0],3),np.uint8)
        cv2.circle(a,(15+int(i*(size[0]-30)/max(1,count-1)),size[1]//2),13,(255,255,255),-1)
        frames.append(Image.fromarray(a))
    path=Path(folder)/'source.gif'; frames[0].save(path,save_all=True,append_images=frames[1:],duration=delay,loop=0)
    return path

class StudioTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.p=Path(self.tmp.name); self.s=Settings(width=320,height=160,columns=80,fps=10,seconds=.5); self.media=fixture(self.p)
    def tearDown(self): self.tmp.cleanup()
    def test_exports(self):
        for fmt in ('gif','apng','png','txt'):
            out=export(self.p/('x.'+fmt),'Media',self.media,self.s,fmt)
            self.assertGreater(out.stat().st_size,0)
            if fmt in ('gif','apng'):
                with Image.open(out) as im: self.assertEqual(im.n_frames,5); self.assertEqual(im.info['loop'],0); self.assertEqual(im.size,(320,160))
    def test_transparency(self):
        for fmt in ('gif','apng','png'):
            out=export(self.p/('alpha.'+fmt),'Media',self.media,replace(self.s,transparent=True),fmt)
            with Image.open(out) as im:
                for i in range(im.n_frames):
                    im.seek(i); a=np.asarray(im.convert('RGBA'))[:,:,3]; self.assertEqual(a.min(),0); self.assertGreater(a.max(),0)
    def test_video_and_image(self):
        p=self.p/'source.mp4'; writer=cv2.VideoWriter(str(p),cv2.VideoWriter_fourcc(*'mp4v'),10,(160,80)); self.assertTrue(writer.isOpened())
        for i in range(8):
            a=np.zeros((80,160,3),np.uint8); cv2.circle(a,(15+15*i,40),13,(255,255,255),-1); writer.write(a)
        writer.release(); src=Source(path=p); a=src.frame(0); b=src.frame(.4); self.assertFalse(np.array_equal(a,b)); self.assertTrue(np.array_equal(a,src.frame(0))); src.close()
        p2=self.p/'img.png'; Image.fromarray(a).save(p2); src=Source(path=p2); self.assertTrue(np.array_equal(a,src.frame(0))); src.close()
        out=export(self.p/'video.gif','Media',p,replace(self.s,start=.2,loop='Ping-pong'),'gif');
        with Image.open(out) as im: self.assertEqual(im.n_frames,8)
    def test_mp4(self):
        p=export(self.p/'movie.mp4','Media',self.media,self.s,'mp4'); cap=cv2.VideoCapture(str(p)); self.assertTrue(cap.isOpened()); self.assertEqual(int(cap.get(cv2.CAP_PROP_FRAME_COUNT)),5); ok,frame=cap.read(); cap.release(); self.assertTrue(ok); self.assertEqual(frame.shape[:2],(160,320))
    def test_cancel_and_validation(self):
        p=self.p/'cancel.gif'; p.write_bytes(b'old')
        with self.assertRaises(InterruptedError): export(p,'Media',self.media,self.s,'gif',cancel=lambda:True)
        self.assertEqual(p.read_bytes(),b'old')
        with self.assertRaisesRegex(ValueError,'Columns'): Renderer(replace(self.s,columns=0))
        with self.assertRaisesRegex(ValueError,'Width'): replace(self.s,width=5000).validate()
        for bad_color in ('#-12345','#123_45','#gggggg'):
            with self.assertRaisesRegex(ValueError,'#RRGGBB'): replace(self.s,background=bad_color).validate()
        for bad_width in (100.5,True):
            with self.assertRaises(TypeError): replace(self.s,width=bad_width).validate()
            project=self.p/'bad-type.json'
            project.write_text(json.dumps({'settings':{'width':bad_width},'source':'source.gif'}),encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'project'): read_project(project)
    def test_natural_default(self):
        from ashenmere_ascii.workspace import startup_settings
        s=startup_settings(); self.assertEqual((s.columns,s.font_ratio,s.luminance),(200,.7,1)); self.assertEqual((s.brightness,s.contrast,s.gamma,s.saturation),(0,1,1,1)); self.assertFalse(hasattr(s,'method'))
    def test_portrait_export(self):
        from ashenmere_ascii.workspace import startup_settings, QUICK_CANVASES
        s=startup_settings(); w,h=QUICK_CANVASES['Portrait Full HD (1080 × 1920)']; replace(s,width=w,height=h).validate()
        s=replace(s,width=360,height=640,seconds=.3,fps=10)
        p=export(self.p/'portrait.png','Media',self.media,s,'apng')
        with Image.open(p) as im: self.assertEqual(im.size,(360,640)); self.assertEqual(im.n_frames,3); self.assertEqual(im.info['loop'],0)
    def test_crop_pixels_and_text(self):
        a=np.random.default_rng(10).integers(0,256,(100,200,3),dtype=np.uint8); p=self.p/'img.png'; Image.fromarray(a).save(p)
        s=replace(self.s,crop='0.25,0.1,0.75,0.9'); baseline=Renderer(replace(s,crop='')); cropped=Renderer(s)
        np.testing.assert_array_equal(crop_rgb(a,s.crop),a[10:90,50:150]); np.testing.assert_array_equal(np.asarray(cropped.render(a)),np.asarray(baseline.render(a[10:90,50:150]))); self.assertEqual(cropped.text(a),baseline.text(a[10:90,50:150]));
        out=export(self.p/'cropped.png','Media',p,s,'png');
        with Image.open(out) as im: np.testing.assert_array_equal(np.asarray(im),np.asarray(cropped.render(a)))
    def test_crop_invalid(self):
        for c in ('0,0,0,1','0,0,2,1','bad','0,0,nan,1'):
            with self.assertRaises(ValueError): replace(self.s,crop=c).validate()
    def test_migration(self):
        from dataclasses import asdict
        d=asdict(self.s); d.update(method='Natural',font_size=10,glow=0,zoom=1); s,notes=migrate_settings(d); self.assertEqual(s,self.s); self.assertEqual(notes,[])
        d.update(method='Cinematic',glow=.3); s,notes=migrate_settings(d); self.assertEqual(len(notes),2); self.assertFalse(hasattr(s,'method'))
    def test_invalid_project(self):
        project = self.p / 'project.json'
        for data in ([], {'settings': []}, {'settings': {}, 'timing_exact': []},
                     {'settings': {}, 'timing_exact': {'fps': '1/0'}},
                     {'settings': {'width': 'wide'}}, {'settings': {}, 'source': ['source.gif']}):
            with self.subTest(data=data):
                project.write_text(json.dumps(data), encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'project'):
                    read_project(project)

    def test_project_save_keeps_existing_file_on_failure(self):
        project = self.p / 'project.json'
        source = str(self.media)
        write_project(project, 'Media', source, self.s, None)
        previous = project.read_bytes()
        with patch.object(Path, 'replace', side_effect=PermissionError('file locked')):
            with self.assertRaises(PermissionError):
                write_project(project, 'Media', source, replace(self.s, fps=20), None)
        self.assertEqual(project.read_bytes(), previous)
        self.assertEqual(set(self.p.iterdir()), {project, self.media})
        path, settings, legacy, notes = read_project(project)
        self.assertEqual(path, source)
        self.assertEqual(settings, self.s)
        self.assertFalse(legacy)
        self.assertEqual(notes, [])

    def test_removed_demos(self):
        with self.assertRaisesRegex(ValueError,'removed'): Source('Iris')
    def test_ramps_and_tints(self):
        a=np.full((80,160,3),150,np.uint8)
        for ramp in ('Detailed','Classic','Binary','Blocks','Fine lines'):
            r=Renderer(replace(self.s,ramp=ramp,color='Green')); self.assertTrue(set(r.text(a).replace('\n',''))<=set(r.ramp)); self.assertGreater(np.asarray(r.render(a)).max(),0)
if __name__=='__main__': unittest.main()
