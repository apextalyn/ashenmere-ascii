import unittest, tempfile
from unittest.mock import patch
from pathlib import Path
from dataclasses import replace
import av
import cv2
import numpy as np
from ashenmere_ascii.studio_encoding import Encoder, software_encoder, probe_hardware
from ashenmere_ascii.studio_engine import Settings, export, Renderer
from ashenmere_ascii.studio_gpu import pack_cells
from .test_studio import fixture

class AccelerationTests(unittest.TestCase):
    def test_all_alpha_color_pairs(self):
        c=np.tile(np.arange(256,dtype=np.uint8),(256,1)); a=c.T.copy()
        expected=((c.astype(np.uint16)*a+127)//255).astype(np.uint8)
        actual=cv2.multiply(c,a,scale=1/255,dtype=cv2.CV_8U)
        np.testing.assert_array_equal(actual,expected)
    def test_probe_missing_encoder(self):
        with patch('ashenmere_ascii.studio_encoding.HARDWARE_OPTIONS',
                   (('missing_h264_encoder', 'yuv420p', (), 'Missing'),)):
            self.assertIsNone(probe_hardware(640,480,30))
    def test_probe_rejects_unusable_encoder(self):
        with patch('ashenmere_ascii.studio_encoding._probe_encoder',return_value=False):
            self.assertIsNone(probe_hardware(640,480,30))
    def test_fallback_when_actual_encode_fails(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td); src=fixture(p); s=Settings(width=160,height=80,columns=40,seconds=.3,fps=10,hardware_encode=True); messages=[]
            base=export(p/'base.mp4','Media',src,replace(s,hardware_encode=False),'mp4')
            bad=Encoder('invalid_encoder','yuv420p',(), 'Broken GPU')
            with patch('ashenmere_ascii.studio_engine.probe_hardware',return_value=bad):
                out=export(p/'fallback.mp4','Media',src,s,'mp4',status=messages.append)
            self.assertTrue(any('restarting on CPU' in m for m in messages)); self.assertEqual(base.read_bytes(),out.read_bytes())
    def test_unavailable_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td); src=fixture(p); s=Settings(width=160,height=80,columns=40,seconds=.2,fps=10,hardware_encode=True); messages=[]
            with patch('ashenmere_ascii.studio_engine.probe_hardware',return_value=None):
                out=export(p/'fallback.mp4','Media',src,s,'mp4',status=messages.append)
            self.assertTrue(out.stat().st_size>100); self.assertTrue(any('unavailable' in m for m in messages))
    def test_quality_options_and_sharp_size(self):
        from ashenmere_ascii.studio import sharp_size
        from ashenmere_ascii.studio_encoding import HARDWARE_OPTIONS, SOFTWARE_OPTIONS
        self.assertEqual(sharp_size(1120,720,200),(2000,1286))
        self.assertEqual(sharp_size(1920,1080,150),(1920,1080))
        w,h=sharp_size(100,400,400); self.assertLessEqual(max(w,h),4096); self.assertLessEqual(w*h,8847360)
        enc=software_encoder()
        self.assertEqual((enc.codec,enc.pix_fmt,enc.options,enc.threads),
            ('libx264','yuv420p',SOFTWARE_OPTIONS,4))
        self.assertEqual(HARDWARE_OPTIONS[0][:3],
            ('h264_nvenc','yuv420p',(('preset','p7'),('tune','hq'),('rc','constqp'),('qp','16'),('profile','high'))))
    def test_legacy_fine_color_migrates(self):
        from ashenmere_ascii.studio_engine import migrate_settings
        from dataclasses import asdict
        s=Settings(width=2000,height=2000,hardware_encode=True)
        migrated,notes=migrate_settings(dict(asdict(s),video_quality='Fine color (4:4:4)'))
        self.assertEqual(s,migrated); self.assertTrue(any('4:2:0' in n for n in notes))
        self.assertNotIn('video_quality',asdict(migrated))
        normal,notes=migrate_settings(dict(asdict(s),video_quality='High (compatible)'))
        self.assertEqual(s,normal); self.assertFalse(notes)
    def test_compatible_export_format(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td); src=fixture(p); s=Settings(width=160,height=80,columns=40,seconds=.3,fps=10)
            out=export(p/'high.mp4','Media',src,s,'mp4')
            with av.open(str(out)) as container:
                stream=container.streams.video[0]
                self.assertEqual(stream.codec_context.name,'h264')
                self.assertEqual(stream.codec_context.pix_fmt,'yuv420p')
                self.assertEqual(stream.codec_context.profile,'High')
                frames=list(container.decode(stream))
                self.assertEqual(len(frames),3)
    def test_shader_input_packing(self):
        r=Renderer(Settings(width=320,height=200,columns=40,background='#a23c7f'))
        a=np.random.default_rng(42).integers(0,256,(100,200,3),dtype=np.uint8)
        ids,c,active=r.cells(a); packed=pack_cells(ids,c,active)
        self.assertEqual(packed.shape,(r.rows,r.cols))
        np.testing.assert_array_equal((packed>>24)&127,ids)
        np.testing.assert_array_equal((packed>>31)!=0,active)
        for i in range(3): np.testing.assert_array_equal((packed>>(i*8))&255,c[:,:,i])
