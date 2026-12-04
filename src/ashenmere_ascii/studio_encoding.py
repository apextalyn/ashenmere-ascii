"""Optional H.264 hardware encoding via PyAV.
The bundled software encoder remains the default and fallback.
"""
from dataclasses import dataclass
from fractions import Fraction
import io

import av
import numpy as np


@dataclass(frozen=True)
class Encoder:
    codec: str
    pix_fmt: str
    options: tuple[tuple[str, str], ...]
    label: str
    threads: int = 0


SOFTWARE_OPTIONS = (('preset', 'medium'), ('crf', '16'), ('profile', 'high'))
HARDWARE_OPTIONS = (
    ('h264_nvenc', 'yuv420p', (('preset', 'p7'), ('tune', 'hq'), ('rc', 'constqp'), ('qp', '16'), ('profile', 'high')), 'NVIDIA NVENC'),
    ('h264_amf', 'yuv420p', (('quality', 'quality'), ('rc', 'cqp'), ('qp_i', '12'), ('qp_p', '12'), ('qp_b', '14'), ('profile', 'high')), 'AMD AMF'),
    ('h264_qsv', 'nv12', (('preset', 'slow'), ('global_quality', '12'), ('profile', 'high')), 'Intel Quick Sync'),
)


def software_encoder():
    return Encoder('libx264', 'yuv420p', SOFTWARE_OPTIONS, 'CPU / libx264', threads=4)


def _probe_encoder(encoder, width, height, fps, cancel):
    if cancel():
        raise InterruptedError('Export cancelled.')
    try:
        av.Codec(encoder.codec, 'w')
        rate = (fps if isinstance(fps, Fraction) else Fraction(str(fps))).limit_denominator(1_000_000)
        buf = io.BytesIO()
        with av.open(buf, 'w', format='mp4') as container:
            stream = container.add_stream(encoder.codec, rate=rate, options=dict(encoder.options))
            stream.width = width
            stream.height = height
            stream.pix_fmt = encoder.pix_fmt
            if encoder.threads:
                stream.codec_context.thread_count = encoder.threads
            for i in range(4):
                if cancel():
                    raise InterruptedError('Export cancelled.')
                frame = av.VideoFrame.from_ndarray(np.full((height, width, 3), i * 50, np.uint8), format='rgb24')
                for packet in stream.encode(frame):
                    container.mux(packet)
            for packet in stream.encode():
                container.mux(packet)
        if buf.getbuffer().nbytes <= 100:
            return False
        buf.seek(0)
        decoded = 0
        with av.open(buf, 'r') as container:
            for _ in container.decode(video=0):
                if cancel():
                    raise InterruptedError('Export cancelled.')
                decoded += 1
        return decoded == 4
    except InterruptedError:
        raise
    except (av.FFmpegError, OSError, ValueError):
        return False


def probe_hardware(width, height, fps, cancel=lambda: False):
    """Check encoder availability and encode actual frames at requested size/FPS."""
    for codec, pix_fmt, opts, label in HARDWARE_OPTIONS:
        if cancel():
            raise InterruptedError('Export cancelled.')
        encoder = Encoder(codec, pix_fmt, opts, label)
        if _probe_encoder(encoder, width, height, fps, cancel):
            return encoder
    return None
