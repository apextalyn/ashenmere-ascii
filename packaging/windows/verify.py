# SPDX-License-Identifier: GPL-3.0-or-later
"""Check offline build inputs, graph and PE contents. Only the Slint build is packaged."""
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import sys
import tomllib
import tarfile
import zipfile

import crate_notices
import licenses
import native_notices

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = tomllib.loads((ROOT / "Cargo.toml").read_text("utf8"))["package"]
VERSION = PACKAGE["version"]
TAG = f"v{VERSION}"
RELEASE = f"{PACKAGE['repository']}/releases/tag/{TAG}"
WIN = ROOT / "packaging/windows"
KIT = ROOT / ".runtime/kit"
EVIDENCE = ROOT / ".runtime/evidence"
MANIFEST = "SOURCE-SHA256SUMS.txt"
INVENTORY = (ROOT if (ROOT / "vendor/registry").is_dir() else EVIDENCE) / MANIFEST
TOOLCHAIN = tomllib.loads((ROOT / "rust-toolchain.toml").read_text("utf8"))["toolchain"]["channel"]
HOST = TOOLCHAIN.split("-", 1)[1]
TARGET = KIT / "target/release" / f"{PACKAGE['name']}.exe"
PORTABLE = ROOT / "dist" / f"{PACKAGE['name']}_{VERSION}_windows-x64.zip"
CANDIDATE = EVIDENCE / "candidate.tmp"


def need(ok, message):
    if not ok:
        raise SystemExit(message)


def release_notes(changelog):
    sections = re.split(r"^## ", changelog, flags=re.M)[1:]
    if sections and sections[0].partition("\n")[0] in ("Unreleased", "[Unreleased]"):
        sections = sections[1:]
    heading = f"[{TAG}]({RELEASE})"
    need(sections and re.fullmatch(re.escape(heading) + r" · \d{4}-\d\d-\d\d", sections[0].partition("\n")[0])
         and sum(s.startswith(f"[{TAG}]") for s in sections) == 1,
         f"Expected one latest CHANGELOG.md entry for {TAG}")
    need(len(sections) == 1 or re.match(r"\[v\d", sections[1]),
         "Use ### for topical headings inside a CHANGELOG.md release")
    body = sections[0].partition("\n")[2].strip()
    need(not re.search(r"^#(?!## )|^\*\*Requirements\*\*|/releases/download/|/archive/refs/tags/", body, re.M),
         f"Use only ### headings and leave requirements and downloads out of the notes for {TAG}")
    body, marker, source = body.partition("\n> **Source code**")
    need(not marker or re.fullmatch(r" — \S.*", source), f"Expected one final source note for {TAG}")
    body = body.rstrip()
    if body.startswith("- "):
        body = "### Changes\n\n" + body
    order = ("Changes", "Bugfixes", "Compatibility", "Known limitations")
    topics = re.split(r"^### ", body, flags=re.M)
    names = [section.partition("\n")[0] for section in topics[1:]]
    need(not topics[0] and names and names == [name for name in order if name in names],
         f"Invalid or out-of-order headings in CHANGELOG.md for {TAG}")
    for section in topics[1:]:
        title, _, items = section.partition("\n")
        need(re.match(r"- \S", items.lstrip()), f"Expected a bullet under {title} for {TAG}")
    tree = f"{PACKAGE['repository']}/blob/{TAG}"
    links = (f"[Install and update]({tree}/docs/guide.md#start) · "
             f"[Build instructions]({tree}/CONTRIBUTING.md#rebuild-from-a-release) · "
             f"[Credits]({tree}/NOTICE.md)")
    parts = [body, "**Requirements** — Windows x64 and Consolas Regular."]
    if marker:
        parts.append(marker.strip() + source)
    return "\n\n".join([*parts, links]) + "\n"


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def run(*cmd):
    return subprocess.check_output(cmd, cwd=ROOT, encoding="utf-8", timeout=120)


def checked_inputs(*locks):
    result = {}
    for lock in locks or ("toolchain.lock", "native.lock"):
        for line in (WIN / lock).read_text("utf8").splitlines():
            name, sha, url = line.split()
            file = KIT / "downloads" / url.rsplit("/", 1)[-1]
            need(name not in result and url.startswith("https://") and digest(file) == sha, f"Bad input: {name}")
            result[name] = dict(url=url, sha256=sha, size=file.stat().st_size)
    return result


def native():
    root = KIT / "media/ffmpeg-9.0.2"
    config = (root / "config.h").read_text()
    for name, value in {"GPL":1,"VERSION3":1,"NONFREE":0,"NETWORK":0,"SHARED":0,"STATIC":1,"FFNVCODEC":1,"NVENC":1,"CUDA":1,"CUDA_NVCC":0,"CUDA_SDK":0,"CUDA_LLVM":0,"CUVID":0,"NVDEC":0,"AMF":0,"LIBVPL":0,"LIBMFX":0}.items():
        need(f"#define CONFIG_{name} {value}\n" in config, "Bad FFmpeg flag: " + name)
    features = sorted(re.findall(
        r"^#define CONFIG_(\w+_(?:ENCODER|DECODER|DEMUXER|MUXER|PROTOCOL|PARSER|HWACCEL|BSF)) 1$",
        (root / "config_components.h").read_text(), re.M))
    expected = {
        "DECODER": "FFV1 FLV H263 H264 HEVC MJPEG MPEG1VIDEO MPEG2VIDEO MPEG4 MSMPEG4V2 MSMPEG4V3 PRORES RAWVIDEO VP8 VP9 AAC AC3 ALAC EAC3 FLAC MP3FLOAT MP3 OPUS VORBIS PCM_F32LE PCM_S16BE PCM_S16LE PCM_S24BE PCM_S24LE PCM_S32LE PCM_U8 LIBDAV1D",
        "BSF": "AAC_ADTSTOASC VP9_SUPERFRAME VP9_SUPERFRAME_SPLIT",
        "PARSER": "AAC AC3 AV1 FLAC H264 HEVC MJPEG MPEG4VIDEO MPEGAUDIO OPUS VORBIS VP8 VP9",
        "ENCODER": "LIBX264 AAC H264_NVENC", "DEMUXER": "AVI MATROSKA MOV", "MUXER": "MOV MP4", "PROTOCOL": "FILE",
    }
    need(features == sorted(f"{name}_{kind}" for kind, names in expected.items() for name in names.split()),
         f"Unexpected codecs, accelerators or protocols: {features}")
    libs = [KIT / "media/sdk/lib" / f"lib{lib}.a"
            for lib in ("avformat","avcodec","swscale","swresample","avutil","x264","dav1d")]
    libs.append(KIT / "ft/lib/libfreetype.a")
    include = (KIT / "ft/include/freetype2/freetype/freetype.h").read_text()
    version = re.findall(r"^#define FREETYPE_(?:MAJOR|MINOR|PATCH)\s+(\d+)",include,re.M)
    need(version == ["2","14","3"], "Unexpected FreeType version")
    inputs = checked_inputs()
    loader = root/"compat/w32dlfcn.h"
    need("#define LOAD_FLAGS LOAD_LIBRARY_SEARCH_SYSTEM32" in loader.read_text(),"Driver search path changed")
    headers = KIT/"media/sdk/include/ffnvcodec"
    with tarfile.open(KIT/"downloads"/inputs["nv-codec-headers"]["url"].split("/")[-1]) as archive:
        notices={}
        for name in ("nvEncodeAPI.h","dynlink_cuda.h","dynlink_cuviddec.h","dynlink_nvcuvid.h","dynlink_loader.h"):
            f=headers/name
            src=archive.extractfile("nv-codec-headers-n13.0.19.0/include/ffnvcodec/"+name)
            data=f.read_bytes()
            need(src and src.read()==data,"Mismatched installed header "+name)
            text,end,_=data.partition(b"*/")
            need(end and b"Permission is hereby granted" in text,"Unexpected header terms")
            notices["nv-codec-headers/"+name]=text+end
    results = dict(inputs=inputs,nv_headers={p.name:digest(p) for p in sorted(headers.glob("*.h"))},
                   driver_loader=digest(loader), ffmpeg=[f for f in features if not f.endswith("_BSF")], freetype=".".join(version),
                   libraries={p.name:digest(p) for p in libs},
                   recipes={name:digest(WIN/name) for name in ("prepare.ps1","media.sh","environment.ps1")})
    return results, notices


def license_sources():
    fallback = {}
    for line in (WIN / "notices.lock").read_text().splitlines():
        file, sha, repo, commit, original = line.split()
        path = WIN / "notices" / file
        need(digest(path) == sha, "Notice mismatch: " + file)
        fallback.setdefault(commit,[]).append((path,f"https://github.com/{repo}/blob/{commit}/{original}"))
    return fallback


def packages(edges):
    tree = run("cargo","tree","--frozen","--target",HOST,"-e",edges,"--prefix","none","-f","{p}")
    return {(n,v) for n,v in re.findall(r"(?m)^([\w+-]+) v(\S+)",tree) if n != PACKAGE["name"]}


def terms(expression):
    # The supported alternatives in the locked graph. Fail closed on new combinations.
    if expression == "Apache-2.0 AND MIT":
        return expression
    if expression == "(MIT OR Apache-2.0) AND Unicode-3.0":
        return "MIT AND Unicode-3.0"
    if expression == "GPL-3.0-only OR LicenseRef-Slint-Royalty-free-2.0 OR LicenseRef-Slint-Software-3.0":
        return "GPL-3.0-only"
    choices = set(re.split(r" OR |\s*/\s*",expression))
    for license in ("MIT","Apache-2.0","BSD-2-Clause","BSD-3-Clause","Unicode-3.0","Zlib","BSL-1.0"):
        if license in choices and " AND " not in expression:
            return license
    raise ValueError(f"Review license expression: {expression}")


def graph():
    used = packages("normal,build")
    normal = packages("normal,no-proc-macro")
    graph = json.loads(run("cargo","metadata","--frozen","--format-version","1","--filter-platform",HOST))
    dirs = {(p["name"],p["version"]):Path(p["manifest_path"]).parent
            for p in graph["packages"] if p["source"]}
    records = []
    notices = []
    registry = ROOT/"vendor/registry"
    fallback = license_sources()
    for pkg in tomllib.loads((ROOT / "Cargo.lock").read_text())["package"]:
        key = (pkg["name"],pkg["version"])
        if key not in used:
            continue
        need(pkg["source"]=="registry+https://github.com/rust-lang/crates.io-index",f"Unapproved source: {key}")
        stem = "-".join(key)
        src = dirs[key]
        need(src.is_relative_to(KIT/"cargo/registry/src") and src.name==stem,"Unexpected crate path: "+stem)
        cache = registry if registry.is_dir() else KIT/"cargo/registry/cache"/src.parent.name
        archive = cache / (stem+".crate")
        need(digest(archive)==pkg["checksum"],"Unverified crate: "+stem)
        metadata = tomllib.loads((src/"Cargo.toml").read_text())["package"]
        files = []
        for f in sorted(src.iterdir()):
            if f.is_file() and f.name.lower().startswith(("license","licence","copying","unlicense","copyright","notice")):
                files.append(f)
            if f.is_dir() and f.name.upper()=="LICENSES":
                files.extend(sorted(f.glob("*.txt")))
        origins=[]
        if not files and (src/".cargo_vcs_info.json").exists():
            commit=json.loads((src/".cargo_vcs_info.json").read_text())["git"]["sha1"]
            for f,url in fallback.get(commit,[]):
                files.append(f)
                origins.append(url)
        need(files,"No notice for "+stem)
        records.append(dict(name=key[0],version=key[1],license=metadata.get("license"),
                            selected=terms(metadata["license"]),scope="normal" if key in normal else "build or macro",
                            sha256=pkg["checksum"],bytes=archive.stat().st_size,
                            source=f"https://static.crates.io/crates/{key[0]}/{archive.name}",
                            notices=[f.name for f in files],external_notices=origins))
        for file in files:
            notices.append((stem,file))
    need(len(records)==len(used),"Missing or ambiguous crate lock entry")
    return records, notices, {"-".join(k): dirs[k] for k in used}


def inspect(exe):
    pe=run("llvm-objdump","-p",exe)
    imports=sorted({s.lower() for s in re.findall(r"DLL Name: (\S+)",pe)})
    allowed=set("kernel32 user32 comdlg32 ntdll bcryptprimitives shell32 gdi32 imm32 ole32 dwmapi uxtheme dwrite combase oleaut32 uiautomationcore comctl32 shlwapi advapi32 bcrypt winmm".split())
    need("pei-x86-64" in pe or "coff-x86-64" in pe,"Expected x64 PE")
    need(imports and all(s.removesuffix(".dll") in allowed or s.startswith("api-ms-win-") for s in imports),
         f"Unexpected DLL import: {imports}")
    data=exe.read_bytes()
    need((ROOT/"assets/Inter.ttf").read_bytes() in data,"Inter was not embedded")
    need((ROOT/"assets/ashenmere.png").read_bytes() in data,"Missing artwork")
    for value in (str(Path.home()),Path.home().as_posix(),"/c/Users/"+Path.home().name):
        for encoding in ("utf-8","utf-16le"):
            need(value.encode(encoding).lower() not in data.lower(),"Build profile path found in binary")
    flags=run(exe,"--ffmpeg").strip()
    need("GPL version 3 or later" in flags and "FFmpeg 9.0.2" in flags and
         all(s in flags for s in ("--enable-gpl","--enable-version3","--disable-network","--enable-static","--enable-libx264","--enable-libdav1d","--enable-ffnvcodec","--enable-nvenc","h264_nvenc"))
         and "--enable-nonfree" not in flags,"Invalid FFmpeg configuration")
    need(data.count(b"DXBC")>=4,"Missing offline DirectCompute shaders")
    shaders={p.name:digest(p) for p in (ROOT/"native/gpu.hlsl",ROOT/"native/gpu.c",ROOT/"native/shader.c",
                                       Path(os.environ["SystemRoot"])/"System32"/"d3dcompiler_47.dll")}
    return dict(imports=imports,bytes=len(data),sha256=digest(exe),ffmpeg=flags,shaders=shaders)


def materials(notices, dirs, inputs):
    names = {"LICENSE":ROOT/"LICENSE",
             "NOTICE.md":ROOT/"NOTICE.md","Inter-OFL.txt":ROOT/"assets/Inter-OFL.txt",
             "dav1d.txt":KIT/"media/dav1d-1.5.4/COPYING",
             "FreeType-FTL.txt":KIT/"ftbuild/freetype-2.14.3/docs/FTL.TXT",
             "LLVM.txt":KIT/"tool/native/llvm-mingw-20261202-ucrt-x86_64/LICENSE.TXT",
             "Rust-library.html":KIT/"llvmrust/share/doc/rust/COPYRIGHT-library.html"}
    for f in (KIT/"llvmrust/share/doc/rust/licenses").glob("*.txt"):
        names["rust/"+f.name]=f
    ff=KIT/"media/ffmpeg-9.0.2"
    for f in [ff/"LICENSE.md",*sorted(ff.glob("COPYING*"))]:
        names["ffmpeg/"+f.name]=f
    x264=next((KIT/"media").glob("x264-*"))
    for name in ("COPYING","AUTHORS"):
        names["x264/"+name+".txt"]=x264/name
    for crate,f in notices:
        name=f"crates/{crate}/{f.name}"
        need(name not in names,"Conflicting notice: "+name)
        names[name]=f
    extra=native_notices.collect(KIT, inputs)
    extra.update(crate_notices.collect(dirs))
    need(digest(WIN/"notices/CC-BY-4.0.txt")=="9ba9550ad48438d0836ddab3da480b3b69ffa0aac7b7878b5a0039e7ab429411","CC BY terms changed")
    for path in ["PATENTS", "packaging/windows/notices/CC-BY-4.0.txt"]:
        extra[Path(path).name]=(ROOT/path).read_bytes()
    need(digest(ROOT/"PATENTS")=="661fb8e504744e95587b556b94a58343448300606a41bea8c7a9b97125696e61","AOM patent terms changed")
    need(set(extra).isdisjoint(names),"Conflicting additional notices")
    names.update(extra)
    need(len(names)==len({k.casefold() for k in names}),"Conflicting Windows paths")
    return {name: v if isinstance(v, bytes) else v.read_bytes() for name, v in names.items()}


def package(records, documents):
    notes = release_notes((ROOT / "CHANGELOG.md").read_text("utf8"))
    (EVIDENCE / "release-notes.md").write_text(notes, encoding="utf8", newline="\n")
    text = licenses.combine(VERSION, RELEASE, digest(INVENTORY), records, documents, EVIDENCE)
    names = {"Ashenmere ASCII.exe":TARGET.read_bytes(), "LICENSES.txt":text}
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in names.items()}
    with zipfile.ZipFile(CANDIDATE, "w") as z:
        for name, data in names.items():
            info = zipfile.ZipInfo(name, (2000, 1, 1, 0, 0, 0))
            z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    (EVIDENCE/"portable-files.json").write_text(json.dumps(hashes,indent=2),encoding="utf-8")
    subprocess.run([sys.executable, "-B", "tools/check_portable.py", "--candidate"],
                   cwd=ROOT, timeout=180, check=True)
    PORTABLE.parent.mkdir(exist_ok=True)
    CANDIDATE.replace(PORTABLE)
    print(PORTABLE.name,PORTABLE.stat().st_size,digest(PORTABLE))


if __name__=="__main__":
    EVIDENCE.mkdir(exist_ok=True,parents=True)
    stamp=KIT/"native-inputs.json"
    native_info,headers=native()
    if sys.argv[1:]==["--record-native"]:
        with stamp.open("x",encoding="utf-8") as f:
            json.dump(native_info,f,indent=2)
        print("Native SDK and inputs recorded.")
    else:
        need(json.loads(stamp.read_text())==native_info,"SDK or source lock changed. Rebuild in a fresh directory.")
        deps,notices,dirs=graph()
        (EVIDENCE/"slint-crates.json").write_text(json.dumps(deps,indent=2),encoding="utf-8")
        print(len(deps),"locked archives verified")
        if sys.argv[1:]==["--package"]:
            native_info["binary"]=inspect(TARGET)
            need("uiautomationcore.dll" in native_info["binary"]["imports"],"Expected the accessible Windows build")
            native_info["bitstream_filters"]=sorted(re.findall(r"^#define CONFIG_(\w+_BSF) 1$",
                (KIT/"media/ffmpeg-9.0.2/config_components.h").read_text(),re.M))
            (EVIDENCE/"provenance.json").write_text(json.dumps(native_info,indent=2),encoding="utf-8")
            package(deps, materials(notices, dirs, native_info["inputs"]) | headers)
