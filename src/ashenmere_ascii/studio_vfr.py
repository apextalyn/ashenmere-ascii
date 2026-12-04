"""Decode presentation timestamps and carry them through the FFmpeg pipe."""
from array import array
from bisect import bisect_left, bisect_right
from collections import OrderedDict
from contextlib import ExitStack
from dataclasses import dataclass
from fractions import Fraction
from heapq import merge
from math import floor, lcm
from pathlib import Path
from threading import Lock

import av
from av.stream import Disposition
import numpy as np


@dataclass(frozen=True)
class VideoClock:
    stream: int
    base: Fraction
    pts: array
    end: int
    has_audio: bool

    @property
    def origin(self):
        return self.pts[0] * self.base

    @property
    def duration(self):
        return (self.end - self.pts[0]) * self.base

    def tick_at(self, time):
        return self.pts[0] + time / self.base

    def index_at(self, time):
        return max(0, bisect_right(self.pts, self.tick_at(time)) - 1)

    def time_at(self, index):
        return (self.pts[index] - self.pts[0]) * self.base

    def constant_rate(self):
        step = self.end - self.pts[-1]
        if all(pts == self.pts[0] + step*i for i, pts in enumerate(self.pts)):
            return 1 / (step * self.base)
        return None


_clocks = OrderedDict()
_clock_lock = Lock()


def video_clock(path, cancel):
    stat = path.stat()
    key = (path.resolve(), stat.st_size, stat.st_mtime_ns)
    with _clock_lock:
        if key in _clocks:
            _clocks.move_to_end(key)
            return _clocks[key]
    clock = _decode_clock(path, cancel)
    with _clock_lock:
        _clocks[key] = clock
        if len(_clocks) > 4:
            _clocks.popitem(last=False)
    return clock


def _decode_clock(path, cancel):
    # Decode presentation frames. Container packet count and packet order are separate.
    pts = array('q')
    with av.open(path) as media:
        stream = next((s for s in media.streams.video if not s.disposition & Disposition.attached_pic), None)
        if stream is None or not stream.time_base:
            return None
        last_duration = 0
        for frame in media.decode(stream):
            if cancel():
                raise InterruptedError('Video scan cancelled.')
            if frame.pts is None or frame.time_base != stream.time_base or (pts and frame.pts <= pts[-1]):
                return None
            pts.append(frame.pts)
            last_duration = frame.duration
        if not pts:
            return None
        # A video stream's end takes precedence over a decoder's nominal frame duration.
        end = stream.start_time + stream.duration if stream.duration and stream.start_time is not None else 0
        if end <= pts[-1]:
            end = pts[-1] + last_duration
        if end <= pts[-1]:
            return None
        return VideoClock(stream.index, stream.time_base, pts, end, bool(media.streams.audio))


class VideoReader:
    def __init__(self, path, clock, cancel):
        self.path = path
        self.clock = clock
        self.cancel = cancel
        self._open()
        self.index = -1
        self.rgb = None

    def _open(self):
        self.media = av.open(self.path)
        self.stream = self.media.streams[self.clock.stream]
        self.frames = self.media.decode(self.stream)

    def read(self, index, cancel=None):
        cancel = self.cancel if cancel is None else cancel
        if index == self.index:
            return self.rgb
        pts = self.clock.pts[index]
        if index < self.index or index - self.index > 48:
            self.frames.close()
            try:
                self.media.seek(pts, stream=self.stream, backward=True)
                self.frames = self.media.decode(self.stream)
                frame = self._find(pts, cancel)
            except av.FFmpegError:
                frame = None
            if frame is None:
                # A missing or imprecise seek index must not change frame identity.
                self.close()
                self._open()
                frame = self._find(pts, cancel)
        else:
            frame = self._find(pts, cancel)
        if frame is None:
            raise ValueError('Decoded video frame does not match its source timestamp.')
        self.rgb = frame.to_ndarray(format='rgb24')
        self.index = index
        return self.rgb

    def _find(self, pts, cancel):
        for frame in self.frames:
            if cancel():
                raise InterruptedError('Video decode cancelled.')
            if frame.pts == pts:
                return frame
            if frame.pts is None or frame.pts > pts:
                break
        return None

    def close(self):
        self.frames.close()
        self.media.close()


class OutputClock:
    def __init__(self, timing):
        # Multiples of the source clock keep all original PTS differences exact.
        if timing.clock is None:
            scale = lcm(timing.fps.numerator, timing.duration.denominator)
            if scale > 1_000_000_000:
                scale = 1_000_000
        else:
            source_scale = timing.clock.base.denominator
            scale = lcm(source_scale, timing.start.denominator, timing.duration.denominator)
            if scale > 1_000_000_000:
                scale = source_scale * max(1, 1_000_000 // source_scale)
            if scale > 1_000_000_000:
                raise ValueError('Video time base exceeds the supported MP4 precision.')
        self.base = Fraction(1, scale)
        self.edges = array('q', (floor(timing.offset(i)*scale + Fraction(1,2)) for i in range(timing.length)))
        self.edges.append(floor(timing.duration*scale + Fraction(1,2)))
        if any(b <= a for a, b in zip(self.edges, memoryview(self.edges)[1:])):
            raise ValueError('Two output frame times overlap at MP4 time-base precision.')

    def index(self, packet):
        pts = packet.pts * packet.time_base / self.base if packet.pts is not None else -1
        index = bisect_left(self.edges, pts)
        if index >= len(self.edges) - 1 or self.edges[index] != pts:
            raise ValueError('Encoder changed an output video timestamp.')
        return index


_AAC_RATES = (96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000, 7350)
_AUDIO_LAYOUTS = {1: 'mono', 2: 'stereo', 3: '3.0', 4: '4.0', 5: '5.0', 6: '5.1'}


def encode_audio(source_path, output_path, start, duration, cancel):
    """Decode, trim, resample if needed, and encode source audio to AAC M4A."""
    try:
        return _encode_audio(source_path, output_path, start, duration, cancel)
    except av.FFmpegError as exc:
        if cancel():
            raise InterruptedError('Export cancelled.') from None
        raise ValueError(f'Audio encoding failed: {exc}') from exc


def _encode_audio(source_path, output_path, start, duration, cancel):
    if cancel():
        raise InterruptedError('Export cancelled.')
    cut_start = start
    cut_end = start + duration
    with av.open(source_path) as inp:
        if not inp.streams.audio:
            return None
        in_stream = inp.streams.audio[0]
        if cut_start > Fraction(1, 2) and in_stream.time_base:
            try:
                inp.seek(max(0, int((cut_start - Fraction(1, 2)) / in_stream.time_base)),
                         stream=in_stream, backward=True)
            except av.FFmpegError:
                pass
        in_rate = in_stream.rate or 48000
        out_rate = in_rate if in_rate in _AAC_RATES else min(_AAC_RATES, key=lambda r: abs(r - in_rate))
        out_layout = _AUDIO_LAYOUTS.get(in_stream.layout.nb_channels if in_stream.layout else 2, 'stereo')
        resampler = None
        fifo = av.audio.fifo.AudioFifo()
        first_out_time = None
        base_pts = None
        remaining = None
        written = 0
        next_in_pts = None
        with av.open(output_path, 'w', format='mp4',
                     options={'movie_timescale': '1000000', 'movflags': '+faststart'}) as out:
            out_stream = out.add_stream('aac', rate=out_rate, layout=out_layout)
            out_stream.bit_rate = 192_000
            out_stream.codec_context.time_base = Fraction(1, out_rate)
            frame_size = out_stream.codec_context.frame_size or 1024

            def push(rframe):
                nonlocal first_out_time, base_pts, remaining, written
                n = rframe.samples
                if first_out_time is None:
                    if rframe.pts is None:
                        return
                    t0 = rframe.pts * rframe.time_base
                    t1 = t0 + Fraction(n, out_rate)
                    if t1 <= cut_start:
                        return
                    if t0 >= cut_end:
                        remaining = 0
                        return
                    i0 = max(0, round((cut_start - t0) * out_rate)) if t0 < cut_start else 0
                    actual_start = t0 + Fraction(i0, out_rate)
                    first_out_time = max(Fraction(0), actual_start - cut_start)
                    base_pts = round(first_out_time * out_rate)
                    remaining = max(0, round((cut_end - actual_start) * out_rate))
                    take = min(n - i0, remaining)
                else:
                    if remaining <= 0:
                        return
                    i0 = 0
                    take = min(n, remaining)
                if take <= 0:
                    return
                arr = rframe.to_ndarray()[:, i0:i0 + take]
                chunk = av.AudioFrame.from_ndarray(np.ascontiguousarray(arr), format='fltp', layout=out_layout)
                chunk.sample_rate = out_rate
                chunk.pts = None
                fifo.write(chunk)
                remaining -= take
                while fifo.samples >= frame_size:
                    if cancel():
                        raise InterruptedError('Export cancelled.')
                    f = fifo.read(frame_size)
                    f.pts = base_pts + written
                    f.time_base = Fraction(1, out_rate)
                    written += f.samples
                    for pkt in out_stream.encode(f):
                        out.mux(pkt)

            for frame in inp.decode(in_stream):
                if cancel():
                    raise InterruptedError('Export cancelled.')
                if frame.pts is None:
                    frame.pts = next_in_pts if next_in_pts is not None else 0
                    frame.time_base = in_stream.time_base
                next_in_pts = frame.pts + round(Fraction(frame.samples, frame.sample_rate) / frame.time_base)
                t0_in = frame.pts * frame.time_base
                if first_out_time is None and t0_in + Fraction(frame.samples, frame.sample_rate) <= cut_start - Fraction(1, 10):
                    continue
                if t0_in >= cut_end + Fraction(1, 10) or (remaining is not None and remaining <= 0):
                    break
                if resampler is None and (frame.format.name, frame.layout.name, frame.sample_rate) == ('fltp', out_layout, out_rate):
                    rframes = (frame,)
                else:
                    if resampler is None:
                        resampler = av.AudioResampler(format='fltp', layout=out_layout, rate=out_rate)
                    rframes = resampler.resample(frame)
                for rf in rframes:
                    push(rf)
            if resampler is not None:
                for rf in resampler.resample(None):
                    push(rf)
            if first_out_time is not None:
                if fifo.samples > 0:
                    if cancel():
                        raise InterruptedError('Export cancelled.')
                    f = fifo.read(fifo.samples)
                    f.pts = base_pts + written
                    f.time_base = Fraction(1, out_rate)
                    written += f.samples
                    for pkt in out_stream.encode(f):
                        out.mux(pkt)
                for pkt in out_stream.encode():
                    out.mux(pkt)
    if first_out_time is None:
        Path(output_path).unlink(missing_ok=True)
        return None
    return output_path


def decode_lead(encoded, clock, cancel):
    seen = bytearray(len(clock.edges) - 1)
    cursor = lead = 0
    with av.open(encoded) as media:
        for packet in media.demux(video=0):
            if cancel():
                raise InterruptedError('Export cancelled.')
            if not packet.size:
                continue
            index = clock.index(packet)
            if seen[index]:
                raise ValueError('Encoder repeated an output video timestamp.')
            seen[index] = 1
            lead = max(lead, cursor - clock.edges[index])
            cursor += clock.edges[index + 1] - clock.edges[index]
    if not all(seen):
        raise ValueError('Encoder dropped an output video frame.')
    return lead


def mux_mp4(encoded, audio, output, clock, lead, cancel):
    try:
        _mux_mp4(encoded, audio, output, clock, lead, cancel)
    except av.FFmpegError as exc:
        raise ValueError(f'MP4 muxing failed: {exc}') from exc


def _mux_mp4(encoded, audio, output, clock, lead, cancel):
    if cancel(): raise InterruptedError('Export cancelled.')
    scale = clock.base.denominator
    with ExitStack() as stack:
        media = stack.enter_context(av.open(encoded))
        sound = stack.enter_context(av.open(audio)) if audio is not None else None
        original_audio = sound.streams.audio[0] if sound is not None and sound.streams.audio else None
        movie_scale = lcm(scale, original_audio.codec_context.sample_rate) if original_audio else scale
        options = {'movflags': '+faststart', 'movie_timescale': str(movie_scale if movie_scale <= 1_000_000_000 else scale),
                   'video_track_timescale': str(scale)}
        dest = stack.enter_context(av.open(output, 'w', format='mp4', options=options))
        video = dest.add_stream_from_template(media.streams.video[0])
        video.time_base = clock.base

        def video_packets():
            # MP4 sample durations follow decode order, including when PTS reorders.
            dts = -lead
            for packet in media.demux(video=0):
                if not packet.size:
                    continue
                index = clock.index(packet)
                packet.stream, packet.time_base = video, clock.base
                packet.pts, packet.dts = clock.edges[index], dts
                packet.duration = clock.edges[index + 1] - packet.pts
                dts += packet.duration
                yield packet

        packets = video_packets()
        if original_audio is not None:
            track = dest.add_stream_from_template(original_audio)

            def audio_packets():
                for packet in sound.demux(original_audio):
                    if packet.size and packet.dts is not None:
                        base = packet.time_base
                        packet.stream, packet.time_base = track, base
                        yield packet

            packets = merge(packets, audio_packets(), key=lambda p: p.dts * p.time_base)
        dest.start_encoding()
        for packet in packets:
            if cancel():
                raise InterruptedError('Export cancelled.')
            dest.mux(packet)
