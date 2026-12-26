# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare media imports with Pillow, FFmpeg and PyAV decodes."""
import hashlib
import json
from fractions import Fraction as F
from io import BytesIO
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory

import av
import numpy as np
from PIL import Image, ImageOps

from media_fixtures import arguments, audio_offset, export, ffmpeg, make_cfr, render_still

exe, evidence = arguments(__doc__)
results = {}


def photos(folder):
    with Image.open("tests/fixtures/pattern.png") as image:
        original = image.convert("RGB")
    alpha = original.copy()
    alpha.putalpha(original.getchannel("G"))
    rotation = Image.Exif()
    rotation[274] = 6
    for name, image, extra in [
        ("RGB.png", original, {}), ("alpha.png", alpha, {}), ("photo.bmp", original, {}),
        ("photo.webp", alpha, dict(lossless=True)), ("photo.jpg", original, dict(quality=98, subsampling=0)),
        ("orientation.jpeg", original, dict(exif=rotation)), ("orientation.png", original, dict(exif=rotation)),
        ("still.gif", original, {}),
    ]:
        src = folder/name
        image.save(src, **extra)
        with Image.open(src) as decoded:
            rgba = ImageOps.exif_transpose(decoded).convert("RGBA")
            rgb = Image.new("RGB", rgba.size)
            rgb.paste(rgba, mask=rgba.getchannel("A"))
        w, h = rgb.size
        settings = dict(width=w*2, height=h*2, columns=32, fit="Cover")
        expected = np.asarray(render_still(exe, folder, rgb, settings).convert("RGB"))
        png = export(exe, src, folder/"frame.png", settings)
        with Image.open(png) as decoded:
            got = np.asarray(decoded.convert("RGB"))
        assert got.shape == expected.shape
        err = np.abs(got.astype(float) - expected)
        txt = export(exe, src, folder/"frame.txt", settings).read_bytes()
        canonical = render_still(exe, folder, rgb, settings, text=True)
        record = dict(size=[w, h], exact_rgb=bool(not err.any()), mae=round(float(err.mean()), 6),
                      text_exact=txt == canonical, sha256=hashlib.sha256(got).hexdigest())
        assert record["mae"] < 4, (name, record)
        if src.suffix not in (".jpg", ".jpeg"):
            assert record["exact_rgb"] and record["text_exact"], (name, record)
        results[name] = record
        print("PASS", name, flush=True)


def matrices(folder, src):
    # Test all eight orthogonal display matrices against FFmpeg's autorotation.
    cfg = dict(width=180, height=180, columns=32)
    for angle in [0, 90, 180, 270]:
        for mirror in [False, True]:
            out = folder/"matrix.mp4"
            flip = ["-display_hflip"] if mirror else []
            ffmpeg("-y", "-display_rotation", angle, *flip, "-i", src, "-c", "copy", out)
            pixels = ffmpeg("-i", out, "-frames:v", "1", "-c:v", "png", "-f", "image2pipe", "-")
            with Image.open(BytesIO(pixels)) as image:
                reference = render_still(exe, folder, image.convert("RGB"), cfg, text=True).decode()
            text = export(exe, out, folder/"frame.txt", cfg).read_bytes().decode()
            # Chroma interpolation may differ if a decoder rotates YUV planes before conversion.
            ratio = sum(a == b for a, b in zip(text, reference)) / len(reference)
            label = f"rotation_{angle}_mirror_{int(mirror)}"
            assert len(text) == len(reference) and ratio > 0.85, (label, ratio)
            results[label] = dict(matching_text_fraction=ratio)
            print("PASS", label, flush=True)


def clip(folder, source, name, start, seconds, fps, loop="Repeat", audio=True):
    cfg = dict(width=160, height=90, columns=22, keep_audio=audio, loop=loop, fps=None)
    exact = {"start": str(start), "seconds": str(seconds)}
    if fps:
        exact["fps"] = str(fps)
    out = export(exe, source, folder/(name+".mp4"), cfg, exact)
    with av.open(str(source)) as src:
        pts = [frame.pts * frame.time_base for frame in src.decode(video=0)]
    origin = pts[0]
    if fps:
        times = [i / fps for i in range(ceil(seconds * fps))]
    else:
        cut = origin + start
        times = [F(0)] + [p - cut for p in pts if cut < p < cut + seconds]
    durations = [b - a for a, b in zip(times, times[1:] + [seconds])]
    if loop == "Ping-pong":
        for duration in durations[-2:0:-1]:
            times.append(times[-1] + durations[-1])
            durations.append(duration)
    with av.open(str(out)) as media:
        frames = list(media.decode(video=0))
        stamps = [f.pts * f.time_base for f in frames]
        assert stamps == times, (name, stamps, times)
        assert [f.duration * f.time_base for f in frames] == durations
        has_sound = bool(media.streams.audio)
        assert has_sound == (audio and loop == "Repeat")
    with av.open(str(out)) as media:
        dts = [p.dts for p in media.demux(video=0) if p.size]
        assert len(dts) == len(times) and all(a < b for a, b in zip(dts, dts[1:]))
    row = dict(frames=len(times), mp4_end=str(times[-1] + durations[-1]), dts_increasing=True,
               exact_pts_and_duration=True, audio=has_sound)
    if has_sound:
        row["offsets"] = [audio_offset(source, origin + start, out, t)
                          for t in (F(1, 5), seconds - F(1, 4))]
    results[name] = row
    print("PASS", name, flush=True)


with TemporaryDirectory(dir=evidence) as work:
    folder = Path(work)
    photos(folder)
    source = folder/"fractional.mov"
    make_cfr(source, F(24000, 1001), 74)
    matrices(folder, source)
    clip(folder, source, "cfr_trim", F(1001, 2000), F(1001, 500), F(24000, 1001))
    vfr = Path("tests/fixtures/rotated-vfr.mp4")
    clip(folder, vfr, "vfr_mid_hold", F(5, 16), F(7, 4), None)
    clip(folder, vfr, "vfr_resampled", F(1, 3), F(1), F(24), audio=False)
    clip(folder, vfr, "ping_pong", F(1, 2), F(1), F(24), "Ping-pong")
(evidence/"imports.json").write_text(json.dumps(results, indent=2) + "\n", "utf-8")
