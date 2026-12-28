# SPDX-License-Identifier: GPL-3.0-or-later
"""Build a plain-text component index pointing to shared, byte-exact notices."""
from hashlib import sha256
from html import unescape
import json
import re


def rust_library(data):
    # The pinned rustc report nests exceptions in divs and includes repeated
    # license files in pre blocks. Strip only its template, never the pre data.
    html = data.decode("utf-8")
    pages = html.split("<h3>📦 ")
    if len(pages) != 232 or html.count("<pre>") != 446:
        raise ValueError("Review the Rust standard library copyright report")
    intro = pages[0].split("<body>", 1)[1]
    intro = re.sub(r'<a href="(https?://[^"]+)">([^<]+)</a>',
                   lambda m: m[2] if m[1] == m[2] else f"{m[2]} ({m[1]})", intro)
    lines = []
    depth = 0
    for line in intro.splitlines():
        depth -= line.count("</div>")
        text = unescape(re.sub("<[^>]+>", "", line)).strip()
        if text:
            lines.append("    " * depth + text)
        depth += line.count("<div ")
    yield "Rust standard library", "\n".join(lines), {}
    count = 0
    for part in pages[1:]:
        name, page = part.split("</h3>", 1)
        fields = re.findall(r"<p><b>(URL|Authors|License):</b> (.*?)</p>", page)
        if [key for key, _ in fields] != ["URL", "Authors", "License"]:
            raise ValueError("Incomplete Rust attribution for " + name)
        meta = "\n".join(key + ": " + unescape(re.sub("<[^>]+>", "", value)) for key, value in fields)
        files = {}
        for file, body in re.findall(
                r"<summary><code>([^<]+)</code></summary>\s*<pre>\n(.*?)\n                </pre>", page, re.S):
            files[unescape(file)] = unescape(body).encode()
        count += len(files)
        yield "Rust · " + unescape(name), meta, files
    if count != html.count("<pre>"):
        raise ValueError("Incomplete Rust license texts")


def components(records, files):
    def take(*names):
        return {name: files.pop(name) for name in names}

    def folder(prefix):
        docs = take(*sorted(n for n in files if n.startswith(prefix)))
        if not docs:
            raise ValueError("Missing notices under " + prefix)
        return docs

    yield "Ashenmere ASCII", ("Windows executable: GPL-3.0-only\nOriginal code: GPL-3.0-or-later\n"
                              "Artwork and documentation: CC BY 4.0"), take("LICENSE", "NOTICE.md", "CC-BY-4.0.txt")
    yield "Inter 4.001", "", take("Inter-OFL.txt")
    yield "FreeType 2.14.3", "", take("FreeType-FTL.txt", "FreeType-other.txt")
    shared = take("x86inc.txt")
    yield "FFmpeg 9.0.2", "Selected: GPL-3.0-or-later", take("ffmpeg/COPYING.GPLv3") | folder("ffmpeg/") | shared
    yield "dav1d 1.5.4", "", take("dav1d.txt", "dav1d-authors.txt", "PATENTS") | shared
    yield "x264 b35605a", "License: GPL-2.0-or-later", folder("x264/") | shared
    yield "NV Codec Headers n13.0.19.0", "", folder("nv-codec-headers/")
    yield "LLVM-MinGW 20261202", "", take("LLVM.txt", "mingw/runtime.txt")
    for pkg in records:
        name = pkg["name"] + "-" + pkg["version"]
        meta = (f"License: {pkg['license']}\nSelected: {pkg['selected']}\n"
                f"Scope: {pkg['scope']}\nSource: {pkg['source']}\n"
                f"Size: {pkg['bytes']} bytes\nSHA-256: {pkg['sha256']}")
        for url in pkg["external_notices"]:
            meta += "\nAdditional notice: " + url
        yield name, meta, folder(f"crates/{name}/")
    for name, meta, docs in rust_library(files.pop("Rust-library.html")):
        if name == "Rust standard library":
            docs = folder("rust/")
        yield name, meta, docs
    if files:
        raise ValueError(f"Unassigned notices: {list(files)}")


def combine(version, source_sha, records, files, evidence):
    header = (f"Ashenmere ASCII {version} | Licenses and notices\n"
              f"Corresponding source: https://github.com/apextalyn/ashenmere-ascii/releases/tag/v{version}\n"
              f"SHA-256 of SOURCE-SHA256SUMS.txt: {source_sha}\n\n"
              "Find a component by name, then search for its numbered heading, e.g. Text 001.\n"
              "Identical documents share one text. Original file names identify their sources.")
    if f"/releases/tag/v{version})".encode() not in files["NOTICE.md"]:
        raise ValueError("Update the source link in NOTICE.md")
    texts = {}
    sections = [header.encode()]
    inventory = {}
    for name, metadata, docs in components(records, dict(files)):
        if name in inventory or not (metadata or docs):
            raise ValueError("Duplicate or empty component: " + name)
        lines = [metadata] if metadata else []
        inventory[name] = {}
        references = {}
        for path, body in docs.items():
            body.decode("utf-8")
            if not body.strip() or b"\n\n=== " in body or b"\0" in body or "|" in path:
                raise ValueError("Invalid license text for " + path)
            number = texts.setdefault(body, len(texts) + 1)
            references.setdefault(number, []).append(path)
            inventory[name][path] = sha256(body).hexdigest()
        for number, paths in references.items():
            lines.append(f"[{number:03}] " + " | ".join(paths))
        sections.append((f"=== {name} ===\n" + "\n".join(lines)).encode())
    for body, number in texts.items():
        sections.append(f"=== Text {number:03} ===\n".encode() + body)
    (evidence / "license-index.json").write_text(json.dumps(inventory, indent=2), encoding="utf-8")
    return b"\n\n".join(sections) + b"\n\nEnd of licenses and notices.\n"
