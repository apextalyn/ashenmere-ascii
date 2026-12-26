# SPDX-License-Identifier: GPL-3.0-or-later
"""Nested notices for Cargo.lock. Source kits retain each original .crate as well."""
from hashlib import sha256
from pathlib import Path
import re

# Supplementary upstream texts outside the .crate archives. Hashes cover exact files.
EXTERNAL = {
    # BSD-3-Clause. Both revisions publish identical bytes.
    "crate-chromium.txt": (
        "845022e0c1db1abb41a6ba4cd3c4b674ec290f3359d9d3c78ae558d4c0ed9308",
        "https://raw.githubusercontent.com/AccessKit/accesskit/f3026222559c7f5f46d8f25cb7404de68eb149f0/LICENSE.chromium",
        "https://raw.githubusercontent.com/AccessKit/accesskit/6d0a5fef47a2b4a4395b8689eb6db9d35874f7f8/LICENSE.chromium",
    ),
    # BSD-3-Clause. Revision cited by Slint's velocity tracker and scroll simulation.
    "crate-flutter.txt": (
        "a598db94b6290ffbe10b5ecf911057b6a943351c727fdda9e5f2891d68700a20",
        "https://raw.githubusercontent.com/flutter/flutter/d6bed8ff6135cdd414f14edc3063f761d47ca846/LICENSE",
    ),
    # IJG. Unmodified jpeg-9a/README. Archive SHA-256:
    # 144aeeb75240241fbfae3f1ddc86829525174ba04405ef9159884f241e112752
    "crate-ijg-9a.txt": (
        "79587bd7d3bdce8a198b835df15b4637f0346c80a26d4f71c37c03c17929cd47",
        "https://www.ijg.org/files/jpegsr9a.zip",
    ),
    # resvg cites Getreuer's Simplified BSD work without a revision. Supplementary
    # attribution from his Alvarez-Mazorra reference implementation. First block of
    # gaussian_conv_am.c + two LFs + BSD_simplified.txt. Archive SHA-256:
    # 9458287ac105d51e60d87a69a6b9107d7540add2fcab362bd5ee18f359219dfd
    "crate-getreuer.txt": (
        "0bf8676a1684e77ebd40305f6d88183a11248c1e2c5daebf57be7518babaa4d7",
        "https://www.ipol.im/pub/art/2013/87/gaussian_20131215.tgz",
    ),
}

# Pinned input, path, inclusive lines, marker. Keep attribution and notices together.
EXCERPTS = (
    ("winit-0.30.13/src/keyboard.rs", 3, 70, "END OF W3C SHORT NOTICE"),
    ("cursor-icon-1.2.0/src/lib.rs", 34, 102, "END OF W3C SHORT NOTICE"),
    ("color_quant-1.1.0/src/lib.rs", 1, 51, "Copyright (c) 1994 Anthony Dekker"),
    ("memoffset-0.9.1/src/raw_field.rs", 1, 19, "Ralf Jung"),
    ("accesskit-0.25.2/src/geometry.rs", 1, 10, "kurbo Authors"),
    ("image-0.25.10/src/codecs/jpeg/transform.rs", 1, 52, "Independent JPEG Group"),
    ("read-fonts-0.41.0/data/glyphlist.txt", 1, 38, "Adobe Glyph List"),
    ("read-fonts-0.47.0/data/glyphlist.txt", 1, 38, "Adobe Glyph List"),
    ("resvg-0.49.0/src/filter/iir_blur.rs", 1, 24, "Simplified BSD License"),
    ("i-slint-core-1.19.1/items/flickable/velocity_tracker.rs", 1, 9, "d6bed8ff6135"),
    ("i-slint-core-1.19.1/animations/simulations/android/spline.rs", 1, 10, "Apache-2.0"),
    ("libm-0.2.16/src/math/acos.rs", 1, 11, "Sun Microsystems"),
    ("libm-0.2.16/src/math/pow.rs", 1, 10, "Sun Microsystems"),
    ("libm-0.2.16/src/math/exp2.rs", 1, 25, "David Schultz"),
    ("libm-0.2.16/src/math/cbrt.rs", 1, 5, "Alexei Sibidanov"),
    ("freetype-sys-0.24.0/freetype2/src/base/fthash.c", 9, 31, "Computing Research Labs"),
    ("freetype-sys-0.24.0/freetype2/src/autofit/ft-hb.c", 1, 25, "Red Hat"),
    ("freetype-sys-0.24.0/freetype2/src/gzip/zlib.h", 1, 29, "Mark Adler"),
)


def collect(dirs: dict[str, Path]) -> dict[str, bytes]:
    """Accept the verified release graph or its source-kit superset."""
    result = {}
    root = Path(__file__).parent

    def append(stem, name, data):
        key = f"licenses/crates/{stem}/{name}"
        if not data.strip() or key in result:
            raise ValueError(f"Bad nested notice: {key}")
        result[key] = data

    def external(name):
        data = (root / "notices" / name).read_bytes()
        if sha256(data).hexdigest() != EXTERNAL[name][0]:
            raise ValueError(f"Changed upstream notice: {name}")
        return data

    for stem, path in sorted(dirs.items()):
        # Keep the relative path for nested files (e.g. multiple libpng LICENSEs).
        for f in sorted(path.rglob("*")):
            if not f.is_file():
                continue
            rel = f.relative_to(path)
            if len(rel.parts) < 2 or rel.parts[0] == "LICENSES":
                continue
            if (f.name.lower().startswith(("license", "licence", "copyright", "copying", "authors",
                                           "notice", "attribution", "ftl.txt"))
                    or f.name.endswith(".license")):
                append(stem, "nested/" + rel.as_posix(), f.read_bytes())
        # Additional copyright lines in the implementation can differ from the
        # generic notice, notably Skia, AccessKit and the embedded color math.
        if stem.startswith(("accesskit", "tiny-skia", "moxcms-", "pxfm-", "pulldown-cmark-", "chrono-")):
            lines = set()
            for f in (path / "src").rglob("*.rs"):
                with f.open("rb") as stream:
                    lines.update(re.findall(rb"(?im)^[/* !]*(?:portions )?copyright [^\r\n]+", stream.read(4096)))
            if lines:
                append(stem, "copyright-lines.txt", b"\n".join(sorted(lines)) + b"\n")

    for item, start, end, marker in EXCERPTS:
        stem, path = item.split("/", 1)
        data = (dirs[stem] / path).read_bytes().splitlines(keepends=True)
        text = b"".join(data[start-1:end])
        if len(data) < end or marker.encode() not in text:
            raise ValueError(f"Review the notice in {item}")
        key = f"licenses/crates/{stem}/embedded-notices.txt"
        result[key] = result.get(key, b"") + f"{path} (lines {start}-{end})\n\n".encode() + text + b"\n"

    chromium = external("crate-chromium.txt")
    for stem in ("accesskit-0.25.2", "accesskit_windows-0.35.3", "accesskit_consumer-0.39.3"):
        append(stem, "Chromium-BSD.txt", chromium)
    append("i-slint-core-1.19.1", "Flutter-BSD.txt", external("crate-flutter.txt"))
    append("image-0.25.10", "IJG-9a-README.txt", external("crate-ijg-9a.txt"))
    append("resvg-0.49.0", "Getreuer-BSD.txt",
           b"The IIR blur in resvg is based on Pascal Getreuer's gaussianiir2d.c (2011),\n"
           b"used under the Simplified BSD License.\n\n"
           b"The header and license text below come from his 2013 IPOL revision.\n\n"
           + external("crate-getreuer.txt"))
    for driver in ("bdf", "pcf"):
        stem = "freetype-sys-0.24.0"
        data = (dirs[stem] / f"freetype2/src/{driver}/README").read_bytes()
        append(stem, driver + "-README.txt", data)
    return result
