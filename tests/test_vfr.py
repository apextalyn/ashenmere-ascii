"""Presentation-time regressions with distinct decoded frames and real encoders."""
from bisect import bisect_right
from dataclasses import replace
from fractions import Fraction
from heapq import merge
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import av
import cv2
import numpy as np

from ashenmere_ascii.studio import source_timing
from ashenmere_ascii.studio_encoding import Encoder, probe_hardware
from ashenmere_ascii.studio_engine import Renderer, Settings, Source, export, plan_timing
from .test_cfr import decode_audio_pcm


SOURCE_PTS = [Fraction(i, 30) for i in (*range(30), *range(30, 90, 3))]
SOURCE_END = Fraction(44, 15)


def make_vfr(path, delay=0, audio=True, audio_delay=0):
    width, height = 160, 90
    y, x = np.indices((height, width))
    selected = (*range(30), *range(30, 90, 3))
    delay_frac = delay if isinstance(delay, Fraction) else Fraction(str(delay))
    audio_delay_frac = audio_delay if isinstance(audio_delay, Fraction) else Fraction(str(audio_delay))
    scale = 15360
    base = Fraction(1, scale)
    edges = [round((p + delay_frac) * scale) for p in (*SOURCE_PTS, SOURCE_END)]

    with tempfile.TemporaryDirectory() as td:
        nut = Path(td) / 'vfr.nut'
        with av.open(str(nut), 'w', format='nut', options={'avoid_negative_ts': 'disabled'}) as c:
            vs = c.add_stream('libx264', rate=30, options={'g': '15', 'bf': '3'})
            vs.width, vs.height, vs.pix_fmt = width, height, 'yuv420p'
            vs.time_base = vs.codec_context.time_base = base
            vs.codec_context.thread_count = 2
            for j, i in enumerate(selected):
                rgb = np.stack(((x * 2 + i * 53) % 256, (y * 3 + i * 71) % 256,
                                ((x ^ y) * 3 + i * 29) % 256), axis=-1).astype(np.uint8)
                frame = av.VideoFrame.from_ndarray(rgb, format='rgb24')
                frame.pts = edges[j]
                frame.time_base = base
                for pkt in vs.encode(frame):
                    c.mux(pkt)
            for pkt in vs.encode():
                c.mux(pkt)

        # Compute B-frame DTS lead so MP4 preserves exact PTS and durations.
        cursor = edges[0]
        lead = 0
        pos_by_pts = {edges[j]: j for j in range(len(selected))}
        with av.open(str(nut)) as r:
            for pkt in r.demux(video=0):
                if not pkt.size:
                    continue
                j = pos_by_pts[round(pkt.pts * pkt.time_base / base)]
                lead = max(lead, cursor - edges[j])
                cursor += edges[j + 1] - edges[j]

        audio_path = Path(td) / 'audio.m4a'
        if audio:
            total_samples = round(Fraction('3.6') * 48000)
            noise = np.random.default_rng(455).uniform(-0.5, 0.5, total_samples).astype(np.float32)
            audio_offset = round(audio_delay_frac * 48000)
            with av.open(str(audio_path), 'w', format='mp4', options={'movie_timescale': '48000'}) as ac:
                as_out = ac.add_stream('aac', rate=48000, layout='mono')
                as_out.bit_rate = 192_000
                as_out.codec_context.time_base = Fraction(1, 48000)
                fsize = as_out.codec_context.frame_size or 1024
                for pos in range(0, total_samples, fsize):
                    chunk = noise[pos:pos + fsize]
                    af = av.AudioFrame.from_ndarray(chunk[None, :], format='flt', layout='mono')
                    af.sample_rate = 48000
                    af.pts = audio_offset + pos
                    af.time_base = Fraction(1, 48000)
                    for pkt in as_out.encode(af):
                        ac.mux(pkt)
                for pkt in as_out.encode():
                    ac.mux(pkt)

        options = {'video_track_timescale': str(scale), 'movie_timescale': str(scale)}
        with av.open(str(nut)) as vm, av.open(str(path), 'w', format='mp4', options=options) as dest:
            vtrack = dest.add_stream_from_template(vm.streams.video[0])
            vtrack.time_base = base

            def vpackets():
                dts = edges[0] - lead
                for pkt in vm.demux(video=0):
                    if not pkt.size:
                        continue
                    j = pos_by_pts[round(pkt.pts * pkt.time_base / base)]
                    pkt.stream, pkt.time_base = vtrack, base
                    pkt.pts, pkt.dts = edges[j], dts
                    pkt.duration = edges[j + 1] - edges[j]
                    dts += pkt.duration
                    yield pkt

            packets = vpackets()
            if audio:
                am = av.open(str(audio_path))
                atrack = dest.add_stream_from_template(am.streams.audio[0])

                def apackets():
                    try:
                        for pkt in am.demux(am.streams.audio[0]):
                            if pkt.size and pkt.dts is not None:
                                base_a = pkt.time_base
                                pkt.stream, pkt.time_base = atrack, base_a
                                yield pkt
                    finally:
                        am.close()

                packets = merge(packets, apackets(), key=lambda p: p.dts * p.time_base)
            dest.start_encoding()
            for pkt in packets:
                dest.mux(pkt)


def decoded(path):
    with av.open(str(path)) as media:
        stream = media.streams.video[0]
        frames = [(f.pts * f.time_base, f.duration * f.time_base, f.to_ndarray(format='rgb24'))
                  for f in media.decode(stream)]
        return frames, stream.duration * stream.time_base


def resample(image):
    return cv2.resize(np.asarray(image), (40, 22), interpolation=cv2.INTER_AREA).astype(np.int16)


class VFRTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.folder = Path(temp.name)
        cls.source = cls.folder / 'uneven.mp4'
        make_vfr(cls.source)
        with av.open(str(cls.source)) as media:
            assert media.streams.video[0].codec_context.has_b_frames
        cls.source_frames, _ = decoded(cls.source)
        assert [t for t, _, _ in cls.source_frames] == SOURCE_PTS
        assert sum(cls.source_frames[-1][:2]) == SOURCE_END
        cls.settings = Settings(width=320, height=180, columns=32, fps=None, seconds=SOURCE_END)
        renderer = Renderer(cls.settings)
        cls.expected = np.array([resample(renderer.render(rgb)) for _, _, rgb in cls.source_frames])

    def assert_video(self, path, pts, end, indices):
        frames, duration = decoded(path)
        self.assertEqual(duration, end)
        self.assertEqual([p for p, _, _ in frames], pts)
        self.assertEqual([d for _, d, _ in frames], [b - a for a, b in zip(pts, pts[1:] + [end])])
        observed = [int(np.argmin(np.abs(self.expected - resample(rgb)).mean(axis=(1, 2, 3))))
                    for _, _, rgb in frames]
        self.assertEqual(observed, indices)

    def assert_audio(self, path, start=Fraction(0), end=SOURCE_END, source=None):
        with av.open(str(path)) as media:
            audio = media.streams.audio[0]
            self.assertEqual(audio.codec_context.name, 'aac')
            self.assertLessEqual(abs(audio.duration * audio.time_base - end), Fraction(1, 200))
        for position in (Fraction(1, 10), end - Fraction(1, 4)):
            a = decode_audio_pcm(source or self.source, start + position, Fraction(3, 20))
            b = decode_audio_pcm(path, position, Fraction(3, 20))
            self.assertEqual(len(a), len(b))
            scores = [np.corrcoef(a[24:-24], b[24 + i:len(b) - 24 + i])[0, 1] for i in range(-24, 25)]
            self.assertLessEqual(abs(int(np.argmax(scores)) - 24), 1)
            self.assertGreater(max(scores), .95)

    def test_metadata_seek_and_full_cpu(self):
        src = Source(path=self.source)
        try:
            self.assertTrue(src.variable_rate)
            self.assertEqual(source_timing(src), (None, SOURCE_END))
            self.assertEqual(src.count, 50)
            for index in (49, 1, 33, 2, 48):
                np.testing.assert_array_equal(src.frame(SOURCE_PTS[index]), self.source_frames[index][2])
        finally:
            src.close()
        out = export(self.folder / 'full-cpu.mp4', 'Media', self.source, self.settings, 'mp4')
        self.assert_video(out, SOURCE_PTS, SOURCE_END, list(range(50)))
        self.assert_audio(out)

    def test_cut_inside_two_frame_holds(self):
        start, end = Fraction(32, 30), Fraction(53, 30)
        s = replace(self.settings, start=start, seconds=end - start)
        out = export(self.folder / 'cut.mp4', 'Media', self.source, s, 'mp4')
        indices = list(range(30, 38))
        pts = [0] + [SOURCE_PTS[i] - start for i in indices[1:]]
        self.assert_video(out, pts, end - start, indices)
        self.assert_audio(out, start, end - start)

    def test_manual_cfr_samples_in_presentation_time(self):
        out = export(self.folder / 'resampled.mp4', 'Media', self.source,
                     replace(self.settings, fps=30), 'mp4')
        pts = [Fraction(i, 30) for i in range(88)]
        self.assert_video(out, pts, SOURCE_END, [bisect_right(SOURCE_PTS, p) - 1 for p in pts])
        self.assert_audio(out)

    def test_delayed_video_uses_video_origin_for_audio(self):
        path = self.folder / 'late-video.mp4'
        make_vfr(path, delay=0.3)
        input_frames, _ = decoded(path)
        self.assertEqual(input_frames[0][0], Fraction(3, 10))
        self.assertEqual(sum(input_frames[-1][:2]), SOURCE_END + Fraction(3, 10))
        out = export(self.folder / 'late-out.mp4', 'Media', path, self.settings, 'mp4')
        self.assert_video(out, SOURCE_PTS, SOURCE_END, list(range(50)))
        self.assert_audio(out, Fraction(3, 10), source=path)

    def test_delayed_audio_keeps_its_offset(self):
        path = self.folder / 'late-audio.mp4'
        make_vfr(path, audio_delay=0.3)
        out = export(self.folder / 'late-audio-out.mp4', 'Media', path, self.settings, 'mp4')
        self.assert_video(out, SOURCE_PTS, SOURCE_END, list(range(50)))
        with av.open(str(path)) as original, av.open(str(out)) as exported:
            a, b = original.streams.audio[0], exported.streams.audio[0]
            self.assertGreater(b.start_time * b.time_base, Fraction(1, 4))
            # The new AAC stream can advertise an extra priming packet.
            self.assertLess(abs(a.start_time * a.time_base - b.start_time * b.time_base), Fraction(1, 40))
        a = decode_audio_pcm(path, Fraction(6, 10), Fraction(2, 10))
        b = decode_audio_pcm(out, Fraction(6, 10), Fraction(2, 10))
        self.assertGreater(np.corrcoef(a, b)[0, 1], .95)

    def test_real_nvenc_with_audio(self):
        hardware = probe_hardware(320, 180, Fraction(375, 22))
        if hardware is None or hardware.codec != 'h264_nvenc':
            self.skipTest('working NVIDIA NVENC unavailable')
        status = []
        out = export(self.folder / 'nvenc.mp4', 'Media', self.source,
                     replace(self.settings, hardware_encode=True), 'mp4', status=status.append)
        self.assertEqual(status[-1], 'Encoded with NVIDIA NVENC')
        self.assert_video(out, SOURCE_PTS, SOURCE_END, list(range(50)))
        self.assert_audio(out)

    def test_hardware_fallback_preserves_timestamps(self):
        bad = Encoder('invalid_encoder', 'yuv420p', (), 'Broken GPU')
        status = []
        with patch('ashenmere_ascii.studio_engine.probe_hardware', return_value=bad):
            out = export(self.folder / 'fallback.mp4', 'Media', self.source,
                         replace(self.settings, hardware_encode=True), 'mp4', status=status.append)
        self.assertIn('Hardware encoding failed · restarting on CPU', status)
        self.assertEqual(status[-1], 'Encoded with CPU / libx264')
        self.assert_video(out, SOURCE_PTS, SOURCE_END, list(range(50)))
        self.assert_audio(out)

    def test_ping_pong_and_cancel(self):
        s = replace(self.settings, start=1, seconds=Fraction(2, 5), loop='Ping-pong')
        src = Source(path=self.source)
        try:
            plan = plan_timing(src, s)
            self.assertEqual([plan.index(float(plan.offset(i))) for i in range(plan.length)],
                             [0, 1, 2, 3, 2, 1])
        finally:
            src.close()
        out = export(self.folder / 'reverse.mp4', 'Media', self.source, s, 'mp4')
        self.assert_video(out, [Fraction(i, 10) for i in range(6)], Fraction(3, 5), [30, 31, 32, 33, 32, 31])
        with av.open(str(out)) as media:
            self.assertFalse(media.streams.audio)
        cancelled = self.folder / 'cancel.mp4'
        cancelled.write_bytes(b'previous export')
        previous_files = set(self.folder.iterdir())
        progress = []
        with self.assertRaises(InterruptedError):
            export(cancelled, 'Media', self.source, self.settings, 'mp4',
                   progress=lambda i, _: progress.append(i), cancel=lambda: len(progress) >= 5)
        self.assertEqual(cancelled.read_bytes(), b'previous export')
        self.assertEqual(set(self.folder.iterdir()), previous_files)

    def test_cold_timestamp_scan_can_be_cancelled(self):
        path = self.folder / 'cold.mp4'
        path.write_bytes(self.source.read_bytes())
        checks = iter([False] * 6 + [True])
        with self.assertRaises(InterruptedError):
            Source(path=path, cancel=lambda: next(checks, True))
        src = Source(path=path)
        try:
            self.assertTrue(src.variable_rate)
            self.assertEqual(src.count, 50)
        finally:
            src.close()
