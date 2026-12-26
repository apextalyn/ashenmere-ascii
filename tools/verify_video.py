# SPDX-License-Identifier: GPL-3.0-or-later
"""Check MP4 timing, rotation, frame order and AAC passthrough with PyAV."""
import hashlib
import json
import subprocess
import time
from fractions import Fraction as F
from pathlib import Path
from tempfile import TemporaryDirectory

import av
import numpy as np
from PIL import Image

from media_fixtures import arguments, audio_offset, ffmpeg, make_cfr, render_still

exe, evidence = arguments(__doc__)
vfr = Path("tests/fixtures/rotated-vfr.mp4")
source_pts = [F(i, 30) for i in (*range(30), *range(30, 90, 3))]
source_end = F(44, 15)
results = {}


def audio(path):
    with av.open(str(path)) as media:
        if not media.streams.audio:
            return None, []
        stream = media.streams.audio[0]
        assert stream.codec_context.name == "aac"
        timing = (stream.start_time * stream.time_base, stream.duration * stream.time_base)
        packets = [(p.pts * p.time_base, hashlib.sha256(bytes(p)).digest())
                   for p in media.demux(stream) if p.size]
        return timing, packets


def frame_order(source, frames, folder, dims):
    settings = dict(width=dims[0], height=dims[1], columns=max(20, min(200, dims[0] // 10)))
    expected = []
    for frame in source.decode(video=0):
        image = Image.fromarray(np.rot90(frame.to_ndarray(format="rgb24")))
        still = render_still(exe, folder, image, settings)
        expected.append(np.asarray(still.convert("RGB"), dtype=np.int16))
    # Compare the movie path with separately decoded, rotated stills.
    observed = []
    for frame in frames:
        data = frame.to_ndarray(format="rgb24").astype(np.int16)
        observed.append(int(np.argmin([np.abs(data - x).mean() for x in expected])))
    assert observed == list(range(len(frames))), observed
    return observed


def check(label, src, dst, dims, pts, end, compare_folder=None):
    start = time.perf_counter()
    subprocess.run([exe, "--video", src, dst, *map(str, dims)], check=True, timeout=60)
    elapsed = round((time.perf_counter() - start) * 1000, 2)
    with av.open(str(dst)) as media:
        stream = media.streams.video[0]
        assert stream.codec_context.name == "h264"
        assert (stream.width, stream.height) == tuple(n + n % 2 for n in dims)
        frames = list(media.decode(video=0))
        stamps = [f.pts * f.time_base for f in frames]
        assert stamps == pts, (label, stamps)
        assert [f.duration * f.time_base for f in frames] == [b-a for a, b in zip(pts, pts[1:] + [end])]
        assert stream.duration * stream.time_base == end
        assert all(f.rotation == 0 for f in frames)
    entry = dict(export_ms=elapsed, frame_count=len(frames), first_pts=str(stamps[0]),
                 last_pts=str(stamps[-1]), end=str(end), pts_and_durations_exact=True,
                 canvas=[frames[0].width, frames[0].height], bytes=dst.stat().st_size)
    with av.open(str(src)) as media:
        original = media.streams.video[0]
        origin = original.start_time * original.time_base
        if compare_folder:
            entry["verified_frame_order"] = frame_order(media, frames, compare_folder, dims)
    source_audio, packets = audio(src)
    output_audio, copied = audio(dst)
    if not source_audio:
        assert not output_audio
        entry["audio"] = "none"
    else:
        lookup = {(t - origin, digest) for t, digest in packets}
        assert copied and all(packet in lookup for packet in copied)
        offsets = [audio_offset(src, origin, dst, t) for t in (F(3, 5), end - F(1, 4))]
        assert abs(sum(output_audio) - end) <= F(1, 200), (label, output_audio, end)
        entry.update(aac_packets_with_identical_payload_and_time=len(copied),
                     aac_start=str(output_audio[0]), aac_duration=str(output_audio[1]), offsets=offsets)
    results[label] = entry
    print("PASS", label, flush=True)


with TemporaryDirectory(dir=evidence) as td:
    root = Path(td)
    check("rotated_vfr", vfr, evidence/"rotated-ascii.mp4", (180, 320), source_pts, source_end, root)
    for label, video_delay, audio_delay in [("late_audio", 0, 0.3), ("late_video", 0.2, 0),
                                            ("silent", 0, None)]:
        src = root/(label + ".mp4")
        sound = [] if audio_delay is None else ["-itsoffset", audio_delay, "-i", vfr]
        mapping = ["-map", "0:v"] + (["-map", "1:a"] if sound else [])
        ffmpeg("-itsoffset", video_delay, "-i", vfr, *sound, *mapping, "-c", "copy", src)
        with av.open(str(src)) as media:
            track = media.streams.video[0]
            assert track.start_time * track.time_base == F(str(video_delay))
            assert bool(media.streams.audio) == bool(sound)
            if audio_delay:
                audio_track = media.streams.audio[0]
                assert audio_track.start_time * audio_track.time_base > F(1, 4)
        check(label, src, root/"out.mp4", (321, 179), source_pts, source_end)
    src = root/"cfr.mp4"
    rate = F(30000, 1001)
    make_cfr(src, rate, 90)
    check("cfr", src, root/"out.mp4", (320, 180), [i/rate for i in range(90)], 90/rate)
(evidence/"video.json").write_text(json.dumps(results, indent=2) + "\n", "utf-8")
