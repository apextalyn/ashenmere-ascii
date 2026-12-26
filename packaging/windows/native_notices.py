# SPDX-FileCopyrightText: 2026 apextalyn
# SPDX-License-Identifier: GPL-3.0-or-later
"""Additional notices from the exact native inputs. No build-time network access."""
from hashlib import file_digest, sha256
from pathlib import Path
import re
import tarfile
import zipfile

HERE = Path(__file__).resolve().parent

# FFmpeg references these authors but omits their complete BSD conditions.
EXTERNAL = {
    "native-glumpy.txt": (
        "https://github.com/glumpy/glumpy/blob/aedb9212a1e00a68b7c4669405a6a8f754daf283/LICENSE.txt",
        "1c14dba0558af52a4b03c5592e0ae169930481e7b83392e1baa2fa364586dc23",
    ),
    "native-gifford.txt": (
        "https://github.com/ruby/ruby/blob/2557f930f024ae4002c59996783ca98d1698c9c1/ext/digest/sha2/sha2.c#L1-L35",
        "b5a56d1f02c6aa8bc81eda610ce7bac9e42431cb6df093839d776f3f289e0eb9",
    ),
}

# Select the actual notice, which in several files follows the LGPL header.
FFMPEG = {
    "libavcodec/aom_film_grain_template.c": "Two Orioles",
    "libavcodec/faandct.c": "Permission to use",
    "libavcodec/jfdctfst.c": "Thomas G. Lane",
    "libavcodec/jfdctint_template.c": "Thomas G. Lane",
    "libavcodec/jrevdct.c": "Thomas G. Lane",
    "libavformat/oggdec.h": "Permission is hereby",
    "libavformat/oggparsevorbis.c": "Permission is hereby",
    "libavutil/adler32.c": "Mark Adler",
    "libavutil/avsscanf.c": "Rich Felker",
    "libavutil/fixed_dsp.c": "MIPS Technologies",
    "libavutil/fixed_dsp.h": "MIPS Technologies",
    "libavutil/libm.h": "Boost Software License",
    "libavutil/mathematics.c": "Boost Software License",
    "libavutil/sha.c": "Aaron D. Gifford",
    "libavutil/softfloat_tables.h": "MIPS Technologies",
    "libavutil/uuid.c": "Theodore Ts'o",
    "libswscale/filters.c": "Nicolas P. Rougier",
}


def require(ok, label):
    if not ok:
        raise ValueError(f"Unverified native notice: {label}")


def sources(archive, include):
    result = {}
    with tarfile.open(archive, "r|*") as src:
        for entry in src:
            name = entry.name.partition("/")[2]
            if entry.isfile() and include(name):
                result[name] = src.extractfile(entry).read().decode("utf-8").replace("\r\n", "\n")
    return result


def notices(files, selectors):
    groups = {}
    for name, marker in sorted(selectors.items()):
        comments = re.findall(r"/\*.*?\*/", files[name], re.S)
        block = next((c for c in comments if marker in c), None)
        require(block, name)
        if name == "libavutil/libm.h":
            # The copyright is in the file header, the Boost terms near erf().
            require("John Maddock" in comments[0], name)
            block = comments[0] + "\n" + block
        if marker == "Adobe Systems Incorporated":
            block = block[block.index("Copyright"):-2].strip()
        groups.setdefault(block, []).append(name)
    return "\n\n".join(", ".join(paths) + "\n" + text for text, paths in groups.items())


def dav1d_authors(files):
    # BSD-2-Clause is already shipped in dav1d.txt. Verify identical conditions
    # before grouping the individual notices from the C and x86 source headers.
    rights = "All rights reserved."
    terms = files["COPYING"].partition(rights)[2].split()
    authors = set()
    for path, data in files.items():
        if path in ("COPYING", "src/ext/x86/x86inc.asm"):
            continue
        block = data.split("*/", 1)[0] if data.startswith("/*") else data.partition("\n\n")[0]
        block = re.sub(r"(?m)^[ \t]*[/*;]+[ \t]*", "", block)
        credits, _, conditions = block.partition(rights)
        require("Copyright" in credits and terms and conditions.split() == terms, path)
        authors.update(line.strip() for line in credits.splitlines() if line.strip())
    require(any("Two Orioles" in c for c in authors), "dav1d")
    return "Additional dav1d copyright notices under the terms in dav1d.txt\n\n" + "\n".join(sorted(authors))


def collect(kit: Path) -> dict[str, bytes]:
    locks = {}
    for line in (HERE / "native.lock").read_text(encoding="utf-8").splitlines():
        name, digest, url = line.split()
        locks[name] = (digest, kit / "downloads" / url.rsplit("/", 1)[1])

    def checked(name):
        expected, path = locks[name]
        with path.open("rb") as f:
            require(file_digest(f, "sha256").hexdigest() == expected, name)
        return path

    result = {}
    with zipfile.ZipFile(checked("llvm.zip")) as z:
        prefix = Path(z.filename).stem + "/x86_64-w64-mingw32/share/mingw32/"
        data = z.read(prefix + "COPYING.MinGW-w64-runtime.txt")
        require(b"MinGW-w64 runtime licensing" in data and b"binary form" in data, "MinGW-w64")
        result["licenses/mingw/runtime.txt"] = data

    ft = sources(checked("freetype"), re.compile(
        r"include/freetype/internal/fthash\.h|src/(?:base/fthash\.c|gzip/zlib\.h|"
        r"autofit/(?:ft-hb-.*|hb-script-list\.h)|(?:bdf|pcf|psaux)/\w+\.[ch])"
    ).fullmatch)
    selected = {}
    for path, text in ft.items():
        for marker in ("Permission is hereby granted", "Permission to use, copy",
                       "Adobe Systems Incorporated", "Jean-loup Gailly"):
            if marker in text:
                selected[path] = marker
                break
    require(len(selected) == 43, "FreeType auxiliary files")
    result["licenses/FreeType-other.txt"] = (notices(ft, selected) + "\n").encode()

    dav = sources(checked("dav1d"), re.compile(
        r"COPYING|src/ext/x86/x86inc\.asm|(?:src/(?:x86/|win32/)?|include/(?:common|dav1d)/)[^/]+\.(?:c|h|asm)"
    ).fullmatch)
    result["licenses/dav1d-authors.txt"] = (dav1d_authors(dav) + "\n").encode()
    x264 = sources(checked("x264"), lambda p: p in ("x264.h", "common/x86/x86inc.asm"))
    ff = sources(checked("ffmpeg"), lambda p: p in FFMPEG or p == "libavutil/x86/x86inc.asm")
    result["licenses/x264/header.txt"] = (notices(x264, {"x264.h": "any later version"}) + "\n").encode()
    credits = [notices(ff, FFMPEG)]
    for name, (url, digest) in EXTERNAL.items():
        data = (HERE / "notices" / name).read_bytes()
        require(re.fullmatch(r"https://github\.com/[^/]+/[^/]+/blob/[0-9a-f]{40}/\S+", url), name)
        require(sha256(data).hexdigest() == digest, name)
        credits.append(url + "\n" + data.decode("utf-8").strip())
    result["licenses/ffmpeg/extra.txt"] = ("\n\n".join(credits) + "\n").encode()

    # x264's ISC macro header also occurs in FFmpeg and dav1d with earlier dates.
    isc = {}
    for name, entry in (("x264", x264["common/x86/x86inc.asm"]),
                        ("FFmpeg", ff["libavutil/x86/x86inc.asm"]),
                        ("dav1d", dav["src/ext/x86/x86inc.asm"])):
        header = entry.partition("\n\n")[0]
        require("Permission to use, copy" in header and "PERFORMANCE OF THIS SOFTWARE." in header, name)
        isc.setdefault(header, []).append(name)
    result["licenses/x86inc.txt"] = "".join(
        ", ".join(names) + "\n" + block + "\n\n" for block, names in isc.items()
    ).encode()
    return result
