# SPDX-FileCopyrightText: 2026 apextalyn
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify animation compositing and timing against independently prepared stills."""
from fractions import Fraction as F
import hashlib
from itertools import accumulate
import json
import os
from pathlib import Path
from struct import pack, unpack_from
from tempfile import TemporaryDirectory
from zlib import compress, crc32

import av
import numpy as np
from PIL import Image, ImageDraw

from media_fixtures import arguments, export, render_still


def poster(path):
    # Specify partial frames and rational delays directly, without millisecond rounding.
    def chunk(tag, data):
        return pack(">I", len(data)) + tag + data + pack(">I", crc32(tag + data))

    def pixels(width, rgba):
        return compress((b"\0" + bytes(rgba) * width) * 90)

    parts = [b"\x89PNG\r\n\x1a\n", chunk(b"IHDR", pack(">IIBBBBB", 160, 90, 8, 6, 0, 0, 0)),
             chunk(b"acTL", pack(">II", 4, 2)), chunk(b"IDAT", pixels(160, (255, 0, 255, 255)))]
    for i, (width, x, num, den, dispose, blend, rgba) in enumerate([
        (80, 0, 1, 60, 0, 1, (200, 0, 0, 128)),
        (80, 0, 1, 30, 2, 1, (0, 0, 200, 128)),
        (40, 40, 2, 30, 1, 0, (0, 80, 0, 255)),
        (40, 80, 1, 100, 0, 0, (200, 200, 0, 255)),
    ]):
        control = pack(">5I2H2B", i*2, width, 90, x, 0, num, den, dispose, blend)
        parts.append(chunk(b"fcTL", control))
        parts.append(chunk(b"fdAT", pack(">I", i*2+1) + pixels(width, rgba)))
    path.write_bytes(b"".join(parts) + chunk(b"IEND", b""))


def apng_intervals(path):
    data = path.read_bytes()
    pos = 8
    while pos < len(data):
        size, tag = unpack_from(">I4s", data, pos)
        if tag == b"fcTL":
            num, den = unpack_from(">HH", data, pos + 8 + 20)
            yield F(num, den or 100)
        pos += 12 + size


def inputs(folder):
    frames = []
    for i, color in enumerate(("red", "lime", "blue", "white")):
        image = Image.new("RGB", (160, 90), color)
        ImageDraw.Draw(image).rectangle((25 * i, 0, 25 * i + 34, 89), fill="black")
        frames.append(image)
    for fmt in ("gif", "webp"):
        path = folder / ("variable." + fmt)
        frames[0].save(path, save_all=True, append_images=frames[1:], loop=3,
                       duration=[30, 110, 50, 70], lossless=True, optimize=False)
        with Image.open(path) as decoded:
            assert decoded.n_frames == len(frames)
            for i, expected in enumerate(frames):
                decoded.seek(i)
                np.testing.assert_array_equal(np.asarray(decoded.convert("RGB")), np.asarray(expected))

    # Unlike a standalone PNG, an APNG poster is excluded from playback.
    poster(folder / "poster.png")
    black, red, mixed = [0, 0, 0], [100, 0, 0], [50, 0, 101]
    rows = [[red, red, black, black], [mixed, mixed, black, black],
            [red, [0, 80, 0], black, black], [red, black, [200, 200, 0], black]]
    poster_frames = [Image.fromarray(np.array([row], "uint8")).resize((160, 90), Image.Resampling.NEAREST)
                     for row in rows]
    return {"variable.gif": frames, "variable.webp": frames, "poster.png": poster_frames}


def verify_image(path, reference, order, delays):
    gif = path.suffix == ".gif"
    observed = []
    errors = []
    with Image.open(path) as file:
        assert file.n_frames == len(order) and file.info["loop"] == 0
        for seq, index in enumerate(order):
            file.seek(seq)
            actual = np.asarray(file.convert("RGBA"))
            expected = np.asarray(reference[index].convert("RGBA"))
            if gif:
                observed.append(F(file.info["duration"], 1000))
                visible = expected[:, :, 3] >= 32
                np.testing.assert_array_equal(actual[:, :, 3], visible.astype("uint8") * 255)
                error = float(np.abs(actual[visible, :3].astype(int) - expected[visible, :3]).mean())
                # GIF's palette may differ from Pillow's quantizer. Compare visible colors.
                assert error < 5, (path.name, seq, error)
            else:
                np.testing.assert_array_equal(actual, expected)
                error = 0.0
            errors.append(error)
    assert (observed if gif else list(apng_intervals(path))) == delays
    return {"max_frame_mae": max(errors), "exact_alpha": True, "exact_delays": True}


def verify_mp4(path, reference, order, delays):
    def resample(frame):
        return np.asarray(frame.resize((40, 22), Image.Resampling.BOX), dtype=np.int16)

    refs = np.stack([resample(frame) for frame in reference])
    errors, found, pts, duration = [], [], [], []
    with av.open(str(path)) as media:
        video = media.streams.video[0]
        assert video.codec_context.name == "h264" and not media.streams.audio
        for frame in media.decode(video=0):
            pts.append(frame.pts * frame.time_base)
            duration.append(frame.duration * frame.time_base)
            sample = resample(frame.to_image())
            diff = np.abs(refs - sample).mean(axis=(1, 2, 3))
            found.append(int(diff.argmin()))
            errors.append(float(diff.min()))
        assert video.duration * video.time_base == sum(delays)
    assert found == order, (path.name, found, order)
    assert pts == [F(0), *accumulate(delays[:-1])] and duration == delays, (pts, duration)
    assert max(errors) < 15, (path.name, errors)
    return {"max_resampled_frame_mae": max(errors), "order": found, "exact_pts": True,
            "exact_durations": True, "audio_streams": 0}


def verify(exe, folder):
    images = inputs(folder)
    results = {}
    font_path = Path(os.environ["WINDIR"]) / "Fonts/consola.ttf"
    results["font_sha256"] = hashlib.sha256(font_path.read_bytes()).hexdigest()

    def run(label, source, fmt, order, delays, **changes):
        settings = dict(width=320, height=180, columns=32, fps=None, seconds=1,
                        transparent=fmt != "mp4")
        settings.update(changes)
        out = folder / (label + "." + fmt)
        export(exe, folder/source, out, settings)
        if fmt == "txt":
            value = render_still(exe, folder, images[source][order[0]], settings, text=True)
            assert out.read_bytes() == value
            result = {"exact_utf8_crlf": True}
        elif fmt == "png":
            expected = render_still(exe, folder, images[source][order[0]], settings)
            with Image.open(out) as file:
                np.testing.assert_array_equal(np.asarray(file), np.asarray(expected))
            result = {"exact_rgba": True}
        else:
            expected = [render_still(exe, folder, image, settings) for image in images[source]]
            check = verify_mp4 if fmt == "mp4" else verify_image
            result = check(out, expected, order, delays)
        result.update(source=source, output=fmt, frames=len(order), delays=list(map(str, delays)),
                      bytes=out.stat().st_size, sha256=hashlib.sha256(out.read_bytes()).hexdigest())
        results[label] = result
        print("PASS", label, flush=True)

    def ms(*values):
        return [F(n, 1000) for n in values]

    order = [0, 1, 2, 3]
    reverse = [0, 1, 2, 3, 2, 1]
    variable = ms(30, 110, 50, 70)
    run("gif_to_gif", "variable.gif", "gif", order, variable)
    run("gif_clip", "variable.gif", "gif", order, ms(10, 110, 50, 40), start=.02, seconds=.205)
    run("apng_clip", "variable.gif", "apng", order, ms(10, 110, 50, 35), start=.02, seconds=.205)
    run("apng_poster", "poster.png", "apng", order, [F(1, 60), F(1, 30), F(1, 15), F(1, 100)])
    run("gif_reverse", "variable.gif", "gif", reverse, variable + ms(50, 110), loop="Ping-pong")
    run("apng_reverse", "variable.webp", "apng", reverse, variable + ms(50, 110), loop="Ping-pong")
    run("webp_manual", "variable.webp", "apng", [0, 1, 3], ms(100, 100, 60), fps=10)
    run("gif_to_mp4", "variable.gif", "mp4", order, variable)
    run("mp4_reverse", "variable.webp", "mp4", reverse, variable + ms(50, 110), loop="Ping-pong")
    run("mp4_custom", "variable.gif", "mp4", [0, 1, 1, 2], ms(50, 50, 50, 50), fps=20, seconds=.2)
    run("png_at_60ms", "variable.gif", "png", [1], [], start=.06)
    run("txt_at_60ms", "variable.gif", "txt", [1], [], start=.06)
    return results


def main():
    exe, evidence = arguments(__doc__)
    with TemporaryDirectory(prefix="Animation test ", dir=evidence) as root:
        results = verify(exe, Path(root))
    report = evidence / "animation-results.json"
    report.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
