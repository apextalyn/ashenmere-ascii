"""End-to-end timing checks against the packets written to MP4."""
from dataclasses import replace
from fractions import Fraction
from math import lcm
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import av
import numpy as np

from ashenmere_ascii.studio import source_timing
from ashenmere_ascii.studio_encoding import Encoder, probe_hardware
from ashenmere_ascii.studio_engine import Settings, Source, export, plan_timing


def make_video(path, rate, count, audio=False, vfr=False, video_delay=0):
    rate = rate if isinstance(rate, Fraction) else Fraction(str(rate))
    delay = video_delay if isinstance(video_delay, Fraction) else Fraction(str(video_delay))
    scale = lcm(rate.numerator, delay.denominator)
    time_base = Fraction(1, scale)
    step = scale * rate.denominator // rate.numerator
    offset = round(delay * scale)
    indices = [i if not vfr or i < 8 else 9 + 3 * (i - 8) for i in range(count)]
    y, x = np.indices((90, 160))

    with av.open(str(path), 'w') as container:
        video = container.add_stream('libx264', rate=rate.limit_denominator(1_000_000))
        video.width, video.height, video.pix_fmt = 160, 90, 'yuv420p'
        video.time_base = video.codec_context.time_base = time_base
        video.codec_context.thread_count = 2

        audio_stream = None
        if audio:
            audio_stream = container.add_stream('aac', rate=48000, layout='mono')
            audio_stream.bit_rate = 192_000
            audio_stream.codec_context.time_base = Fraction(1, 48000)

        for idx in indices:
            rgb = np.stack(((x * 2 + idx * 53) % 256, (y * 3 + idx * 71) % 256,
                            ((x ^ y) * 3 + idx * 29) % 256), axis=-1).astype(np.uint8)
            frame = av.VideoFrame.from_ndarray(rgb, format='rgb24')
            frame.pts = offset + idx * step
            frame.time_base = time_base
            for packet in video.encode(frame):
                container.mux(packet)
        for packet in video.encode():
            container.mux(packet)

        if audio_stream is not None:
            total_seconds = delay + Fraction(indices[-1] + 1, 1) / rate if indices else delay
            total_samples = round(total_seconds * 48000) + 4096
            noise = np.random.default_rng(455).uniform(-0.5, 0.5, total_samples).astype(np.float32)
            frame_size = audio_stream.codec_context.frame_size or 1024
            for pos in range(0, total_samples, frame_size):
                chunk = noise[pos:pos + frame_size]
                aframe = av.AudioFrame.from_ndarray(chunk[None, :], format='flt', layout='mono')
                aframe.sample_rate = 48000
                aframe.pts = pos
                aframe.time_base = Fraction(1, 48000)
                for packet in audio_stream.encode(aframe):
                    container.mux(packet)
            for packet in audio_stream.encode():
                container.mux(packet)


def packet_timing(path):
    with av.open(str(path)) as media:
        stream = media.streams.video[0]
        packets = [(p.pts * p.time_base, p.duration * p.time_base)
                   for p in media.demux(stream) if p.size]
    packets.sort()
    return packets


def decode_audio_pcm(path, offset, length, sample_rate=22050):
    t_start = offset if isinstance(offset, Fraction) else Fraction(str(offset))
    t_dur = length if isinstance(length, Fraction) else Fraction(str(length))
    target = round(t_dur * sample_rate)
    pad = Fraction(1, 50)
    with av.open(str(path)) as media:
        stream = media.streams.audio[0]
        in_rate = stream.rate or sample_rate
        t_end = t_start + t_dur + (pad if in_rate != sample_rate else Fraction(0))
        chunks = []
        for frame in media.decode(stream):
            if frame.pts is None:
                continue
            t0 = frame.pts * frame.time_base
            n = frame.samples
            t1 = t0 + Fraction(n, in_rate)
            if t1 <= t_start:
                continue
            if t0 >= t_end:
                break
            i0 = max(0, round((t_start - t0) * in_rate)) if t0 < t_start else 0
            i1 = min(n, round((t_end - t0) * in_rate)) if t1 > t_end else n
            if i1 > i0:
                arr = frame.to_ndarray()
                mono = arr.mean(axis=0, dtype=np.float32) if arr.shape[0] > 1 else arr[0].astype(np.float32)
                chunks.append(mono[i0:i1].copy())
    raw = np.concatenate(chunks) if chunks else np.empty(0, dtype=np.float32)
    if in_rate == sample_rate:
        return raw[:target]
    resampler = av.AudioResampler(format='flt', layout='mono', rate=sample_rate)
    af = av.AudioFrame.from_ndarray(raw[None, :], format='flt', layout='mono')
    af.sample_rate = in_rate
    af.pts = 0
    out_chunks = [rf.to_ndarray().reshape(-1).copy() for rf in resampler.resample(af)]
    out_chunks.extend(rf.to_ndarray().reshape(-1).copy() for rf in resampler.resample(None))
    out = np.concatenate(out_chunks) if out_chunks else np.empty(0, dtype=np.float32)
    return out[:target]


class CFRTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.folder=Path(temp.name)
        cls.source=cls.folder/'source-2997.mp4'
        cls.rate=Fraction(30000,1001)
        make_video(cls.source,cls.rate,90,audio=True)

    def settings(self,path=None,**changes):
        src=Source(path=path or self.source)
        try:
            fps,seconds=source_timing(src)
            return replace(Settings(width=320,height=180,columns=32,fps=fps,seconds=seconds),**changes)
        finally:
            src.close()

    def assert_video(self,out,rate,count):
        packets=packet_timing(out)
        self.assertEqual(packets,[(index/rate,1/rate) for index in range(count)])
        self.assertEqual(sum(duration for _,duration in packets),count/rate)

    def assert_audio(self,out,start=0,duration=Fraction(3003,1000),source=None):
        end=duration-Fraction(2,5)
        for offset in (Fraction(1,10),end):
            a=decode_audio_pcm(source or self.source,start+offset,Fraction(1,4))
            b=decode_audio_pcm(out,offset,Fraction(1,4))
            self.assertEqual(len(a),len(b))
            margin=40
            scores=[np.corrcoef(a[margin:-margin],b[margin+i:len(b)-margin+i])[0,1]
                    for i in range(-margin,margin+1)]
            self.assertLessEqual(abs(np.argmax(scores)-margin),1)
            self.assertGreater(max(scores),.95)

    def test_full_2997_cpu_and_audio(self):
        out=export(self.folder/'full-cpu.mp4','Media',self.source,self.settings(),'mp4')
        self.assert_video(out,self.rate,90)
        self.assert_audio(out)

    def test_full_23976_and_integer_fps(self):
        for rate,count in ((Fraction(24000,1001),41),(Fraction(25),30)):
            with self.subTest(rate=rate):
                path=self.folder/f'source-{rate.numerator}.mp4'
                make_video(path,rate,count)
                s=self.settings(path)
                self.assertEqual(s.fps,rate)
                self.assertEqual(s.seconds,count/rate)
                out=export(path.with_stem(path.stem+'-out'),'Media',path,s,'mp4')
                self.assert_video(out,rate,count)

    def test_cfr_on_coarse_container_clock(self):
        path=self.folder/'coarse.mkv'
        make_video(path,self.rate,90)
        self.assertEqual(self.settings(path).fps,self.rate)
        out=export(self.folder/'coarse-out.mp4','Media',path,self.settings(path),'mp4')
        self.assert_video(out,self.rate,90)

    def test_audio_uses_first_video_timestamp(self):
        path=self.folder/'late-video.mp4'
        make_video(path,Fraction(25),40,audio=True,video_delay=Fraction(8,25))
        origin=packet_timing(path)[0][0]
        self.assertEqual(origin,Fraction(8,25))
        out=export(self.folder/'late-video-out.mp4','Media',path,self.settings(path),'mp4')
        self.assert_video(out,Fraction(25),40)
        self.assert_audio(out,origin,Fraction(8,5),source=path)

    def test_trim_custom_fps_and_ping_pong(self):
        start=Fraction(1001,2000)
        s=self.settings(start=start,seconds=Fraction(1001,1000))
        out=export(self.folder/'trim.mp4','Media',self.source,s,'mp4')
        self.assert_video(out,self.rate,30)
        self.assert_audio(out,start,30/self.rate)
        custom=replace(s,fps=24,seconds=1,loop='Ping-pong')
        src=Source(path=self.source)
        try:
            plan=plan_timing(src,custom)
            self.assertEqual(list(plan.order()),list(range(24))+list(range(22,0,-1)))
            self.assertEqual(plan.index(float(45/plan.fps)),1)
        finally:
            src.close()
        out=export(self.folder/'ping-pong.mp4','Media',self.source,custom,'mp4')
        self.assert_video(out,Fraction(24),46)
        with av.open(str(out)) as media:
            self.assertFalse(media.streams.audio)
        repeat=replace(custom,fps=Fraction('23.5'),loop='Repeat')
        out=export(self.folder/'custom-repeat.mp4','Media',self.source,repeat,'mp4')
        self.assert_video(out,Fraction(47,2),24)
        self.assert_audio(out,start,Fraction(48,47))

    def test_failed_hardware_export_falls_back_at_exact_rate(self):
        s=self.settings(hardware_encode=True)
        bad=Encoder('invalid_encoder','yuv420p',(),'Broken GPU')
        status=[]
        with patch('ashenmere_ascii.studio_engine.probe_hardware',return_value=bad):
            out=export(self.folder/'fallback.mp4','Media',self.source,s,'mp4',status=status.append)
        self.assertIn('Hardware encoding failed · restarting on CPU',status)
        self.assertEqual(status[-1],'Encoded with CPU / libx264')
        self.assert_video(out,self.rate,90)
        self.assert_audio(out)

    def test_full_2997_real_nvenc(self):
        encoder=probe_hardware(320,180,self.rate)
        if encoder is None or encoder.codec!='h264_nvenc':
            self.skipTest('working NVIDIA NVENC unavailable')
        status=[]
        out=export(self.folder/'full-nvenc.mp4','Media',self.source,
                   self.settings(hardware_encode=True),'mp4',status=status.append)
        self.assertEqual(status[-1],'Encoded with NVIDIA NVENC')
        self.assert_video(out,self.rate,90)
        self.assert_audio(out)

    def test_vfr_is_not_classified_as_exact_cfr(self):
        path=self.folder/'variable.mp4'
        make_video(path,Fraction(30),20,vfr=True)
        pts=[time for time,_ in packet_timing(path)]
        self.assertGreater(len({b-a for a,b in zip(pts,pts[1:])}),1)
        src=Source(path=path)
        try:
            self.assertIsNone(src.cfr_fps)
        finally:
            src.close()
