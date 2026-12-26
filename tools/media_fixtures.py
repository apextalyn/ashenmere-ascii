# SPDX-License-Identifier: GPL-3.0-or-later
"""Local fixture generation and CLI helpers for the optional media checks."""
import argparse
import json
import subprocess
from pathlib import Path

import imageio_ffmpeg
import numpy as np
from PIL import Image


def arguments(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("exe", type=Path)
    parser.add_argument("evidence", nargs="?", type=Path, default=Path(".runtime/evidence"))
    args = parser.parse_args()
    args.evidence.mkdir(exist_ok=True, parents=True)
    return args.exe.resolve(strict=True), args.evidence.resolve()


def ffmpeg(*args):
    return subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error", *map(str, args)],
        stdout=subprocess.PIPE, timeout=60, check=True,
    ).stdout


def make_cfr(path, rate, count):
    ffmpeg("-f", "lavfi", "-i", f"testsrc2=size=160x90:rate={rate}",
           "-f", "lavfi", "-i", "anoisesrc=sample_rate=48000:seed=455",
           "-c:a", "aac", "-b:a", "192k", "-t", f"{float(count / rate):.9f}",
           "-frames:v", count, "-c:v", "libx264", "-threads", "2", path)


def audio_offset(source, start, output, at):
    def samples(path, time):
        pcm = ffmpeg("-ss", f"{float(time):.9f}", "-i", path, "-t", "0.15",
                     "-map", "0:a:0", "-ac", "1", "-ar", "22050", "-f", "f32le", "-")
        return np.frombuffer(pcm, dtype="<f4")

    x, y = samples(source, start + at), samples(output, at)
    assert len(x) == len(y) and len(x) > 3000
    scores = [np.corrcoef(x[24:-24], y[24+i:len(y)-24+i])[0, 1] for i in range(-24, 25)]
    lag, score = int(np.argmax(scores)) - 24, float(max(scores))
    assert abs(lag) <= 1 and score > .95, (output.name, at, lag, score)
    return dict(lag_samples=lag, correlation=score)


def export(exe, source, output, settings, exact=None):
    project = output.with_name("test.json")
    data = dict(version=2, source=str(source.resolve()), settings=settings, canvas="Custom",
                export_format=output.suffix[1:].upper())
    if exact:
        data["timing_exact"] = exact
    project.write_text(json.dumps(data), "utf-8")
    flag = "--render" if output.suffix in (".txt", ".png") else "--export"
    subprocess.run([exe, flag, project, output], stdout=subprocess.DEVNULL,
                   cwd=output.parent, timeout=60, check=True)
    return output


def render_still(exe, folder, image, settings, text=False):
    """Isolate media decoding by rendering an independently decoded RGB frame."""
    src = folder / "reference.png"
    image.save(src)
    out = folder / ("expected.txt" if text else "expected.png")
    export(exe, src, out, settings)
    if text:
        value = out.read_bytes()
        assert b"\r\n" in value and b"\n" not in value.replace(b"\r\n", b"")
        value.decode("utf-8")
        return value
    with Image.open(out) as rendered:
        return rendered.copy()
