# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the extracted Windows application with only OS directories in its PATH."""
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

if not __debug__:
    raise SystemExit("Portable checks require Python assertions.")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packaging/windows"))
from verify import (CANDIDATE, EVIDENCE as ev, INVENTORY, KIT, PACKAGE, PORTABLE,
                    RELEASE, TAG, VERSION, release_notes)

archive = CANDIDATE if sys.argv[1:] == ["--candidate"] else PORTABLE
inputs=Path("tests/fixtures").resolve()
expected=json.loads((inputs/"observations.json").read_text())["renders"]["auto"]["sha256"]
proof=json.loads((ev/"provenance.json").read_text())["binary"]


def check_release_notes():
    notes = (ev / "release-notes.md").read_text("utf8")
    repo = PACKAGE["repository"]
    heading = f"## [{TAG}]({RELEASE}) · 2026-01-01"
    warning = "### Bugfixes\n\n- Fixed export.\n\n### Compatibility\n\n- Back up projects before migration."
    short = f"{heading}\n\n- Updated the editor.\n\n{warning}"
    source = "> **Source code** — Use the separate source ZIP."
    links = (f"[Install and update]({repo}/blob/{TAG}/docs/guide.md#start) · "
             f"[Build instructions]({repo}/blob/{TAG}/CONTRIBUTING.md#rebuild-from-a-release) · "
             f"[Credits]({repo}/blob/{TAG}/NOTICE.md)")
    requirements = "**Requirements** — Windows x64 and Consolas Regular."
    assert release_notes(f"{heading}\n\n- Short update.") == f"### Changes\n\n- Short update.\n\n{requirements}\n\n{links}\n"
    example = f"## Unreleased\n\n- Pending.\n\n{short}\n\n{source}\n\n## [v0.0.1]\n\n- Earlier."
    assert release_notes(example) == (
        f"### Changes\n\n- Updated the editor.\n\n{warning}\n\n{requirements}\n\n{source}\n\n{links}\n")
    for invalid in ("### Known limitations", "### Changes\n\n- Out of order.", "### Compatibility\n\n- Repeated.",
                    "### Features\n\n- Unknown section.", "[ZIP](/releases/download/v1/test.zip)",
                    "[Source](/archive/refs/tags/v1.zip)", requirements, "> **Source code**",
                    f"{source}\n\n{source}", f"{source}\n\n### Known limitations\n\n- Too late.", heading):
        try:
            release_notes(f"{short}\n\n{invalid}")
        except SystemExit:
            continue
        raise AssertionError(f"Accepted invalid release notes: {invalid}")
    assert notes == release_notes(Path("CHANGELOG.md").read_text("utf8"))
    assert f"{requirements}\n\n> **Source code** — " in notes and notes.endswith(f"\n\n{links}\n")
    assert f">{TAG}</text>" in Path("assets/release-badge.svg").read_text("utf8")
    readme = Path("README.md").read_text("utf8")
    for page in (readme, Path("docs/guide.md").read_text("utf8")):
        assert RELEASE in page and f"{repo}/releases/download/{TAG}/{PORTABLE.name}" in page
    for suffix in ("zip", "tar.gz"):
        url = f"{repo}/archive/refs/tags/{TAG}.{suffix}"
        assert url not in notes and url in readme, url


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check_licenses(book):
    book.decode("utf8")
    end=b"\n\nEnd of licenses and notices.\n"
    assert book.startswith(f"Ashenmere ASCII {VERSION} |".encode()) and book.endswith(end)
    header,*pages=book.removesuffix(end).split(b"\n\n=== ")
    assert sha(INVENTORY.read_bytes()).encode() in header and f"Corresponding source: {RELEASE}\n".encode() in header
    expected_index=json.loads((ev/"license-index.json").read_text("utf8"))
    entries={}
    texts={}
    for page in pages:
        label,body=page.split(b" ===\n",1)
        if label.startswith(b"Text "):
            assert int(label[5:])==len(texts)+1
            texts[label[5:]]=body
        else:
            assert label.decode() not in entries
            entries[label.decode()]=body
    assert len(texts)==len(set(texts.values()))
    seen={}
    originals={}
    for title,body in entries.items():
        refs=[(i,path) for i,paths in re.findall(rb"^\[(\d+)\] (.+)$",body,re.M) for path in paths.split(b" | ")]
        seen[title]={path.decode():sha(texts[i]) for i,path in refs}
        assert len(refs)==len(seen[title])
        if not title.startswith("Rust · "):
            originals.update({path.decode():texts[i] for i,path in refs})
    assert seen==expected_index and set(map(sha,texts.values()))=={h for doc in seen.values() for h in doc.values()}
    for name,path in {"LICENSE":"LICENSE","NOTICE.md":"NOTICE.md","PATENTS":"PATENTS",
                      "CC-BY-4.0.txt":"packaging/windows/notices/CC-BY-4.0.txt","Inter-OFL.txt":"assets/Inter-OFL.txt"}.items():
        assert originals[name]==Path(path).read_bytes()
    assert {"FreeType-other.txt","ffmpeg/extra.txt","mingw/runtime.txt"}<=originals.keys()
    for name in ("nvEncodeAPI.h","dynlink_cuda.h","dynlink_cuviddec.h","dynlink_nvcuvid.h","dynlink_loader.h"):
        header=(KIT/"media/sdk/include/ffnvcodec"/name).read_bytes()
        assert originals["nv-codec-headers/"+name]==header.partition(b"*/")[0]+b"*/"
    assert b"This software is based in part on the work of the Independent JPEG Group." in originals["NOTICE.md"]
    assert b"CompuServe Incorporated" in originals["NOTICE.md"]
    blur=originals["crates/resvg-0.49.0/Getreuer-BSD.txt"]
    assert b"gaussianiir2d.c (2011)" in blur and b"Simplified BSD License" in blur
    assert blur.endswith(Path("packaging/windows/notices/crate-getreuer.txt").read_bytes())
    graph=json.loads((ev/"slint-crates.json").read_text("utf8"))
    for crate in graph:
        stem=crate["name"]+"-"+crate["version"]
        assert all(("crates/"+stem+"/"+leaf) in seen[stem] for leaf in crate["notices"])
        assert all(value.encode() in entries[stem] for value in (crate["license"],crate["selected"],
                   crate["scope"],crate["sha256"],crate["source"],*crate["external_notices"]))
        if "slint" in crate["name"]:
            assert crate["selected"]=="GPL-3.0-only"
    return dict(crate_count=len(graph),components=len(entries),texts=len(texts),references=sum(map(len,seen.values())))


if archive == CANDIDATE:
    check_release_notes()

with tempfile.TemporaryDirectory(dir=".runtime/tmp") as td:
    root=Path(td).resolve()
    result={"archive":PORTABLE.name,"archive_sha256":sha(archive.read_bytes()),"checks":[]}
    with zipfile.ZipFile(archive) as z:
        names=z.namelist()
        sums=json.loads((ev/"portable-files.json").read_text("utf8"))
        assert names==["Ashenmere ASCII.exe","LICENSES.txt"] and z.testzip() is None
        assert set(names)==set(sums) and all(sha(z.read(n))==h for n,h in sums.items())
        result.update(check_licenses(z.read("LICENSES.txt")))
        assert sums["Ashenmere ASCII.exe"]==proof["sha256"]
        result.update(files=len(names),exe_sha256=proof["sha256"],payload_bytes=sum(i.file_size for i in z.infolist()))
        app=root/"App"
        z.extractall(app)
    env={k:os.environ[k] for k in ("SYSTEMROOT","WINDIR","SystemDrive","NUMBER_OF_PROCESSORS","PROCESSOR_ARCHITECTURE")}
    env.update(PATH=os.environ["WINDIR"]+r"\System32;"+os.environ["WINDIR"],TEMP=td,TMP=td,APPDATA=td,LOCALAPPDATA=td,USERPROFILE=td)
    def launch(*args, fail=False):
        p=subprocess.run([app/"Ashenmere ASCII.exe",*args],cwd=app,env=env,capture_output=True,timeout=45)
        assert bool(p.returncode)==fail,(p.returncode,p.stderr)
        return p.stdout.decode().strip()
    for trial in range(2):
        if trial:
            app=app.rename(root/"Проверка — portable")
        assert launch("--ffmpeg")==proof["ffmpeg"]
        out=root/"Пример.png"
        txt=root/"text.txt"
        launch("--render",inputs/"pattern.png",out)
        launch("--render",inputs/"project-v2.json",txt)
        assert sha(txt.read_bytes().replace(b"\r\n",b"\n"))==expected["text"]
        assert out.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        prior=sha(out.read_bytes())
        launch("--render",root/"missing.png",out,fail=True)
        assert sha(out.read_bytes())==prior
        same=root/"same.png"
        shutil.copyfile(inputs/"pattern.png",same)
        launch("--render",same,same,fail=True)
        assert same.read_bytes()==(inputs/"pattern.png").read_bytes()
        movie=root/"Video ü.mp4"
        response=launch("--video",inputs/"rotated-vfr.mp4",movie,"180","320")
        assert response=="50 frames exported",response
        assert not list(root.glob(".ashenmere-*"))
        assert set(p.relative_to(app).as_posix() for p in app.rglob("*") if p.is_file())==set(names)
        assert all(sha((app/n).read_bytes())==d for n,d in sums.items())
        result["checks"].append(dict(moved=bool(trial),png_sha256=prior,text_sha256=sha(txt.read_bytes()),
                                     video_sha256=sha(movie.read_bytes()),mp4=response,files_unchanged=True,
                                     kept_previous_on_error=True,refused_source_overwrite=True))
        if trial:
            shutil.copyfile(out,ev/"render.png")
            shutil.copyfile(txt,ev/"render.txt")
    assert result["checks"][0]["png_sha256"]==result["checks"][1]["png_sha256"]
(ev/"portable-check.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
print(json.dumps(result))
