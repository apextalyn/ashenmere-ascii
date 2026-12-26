# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the extracted Windows application with only OS directories in its PATH."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import tomllib
import zipfile

version=tomllib.loads(Path("Cargo.toml").read_text("utf8"))["package"]["version"]
archive=Path(f"dist/ashenmere-ascii_{version}_windows-x64.zip")
ev=Path(".runtime/evidence")
inputs=Path("tests/fixtures").resolve()
expected=json.loads((inputs/"observations.json").read_text())["renders"]["auto"]["sha256"]
proof=json.loads((ev/"provenance.json").read_text())["binary"]
def sha(data):
    return hashlib.sha256(data).hexdigest()

with tempfile.TemporaryDirectory() as td:
    root=Path(td)
    result={"archive":archive.name,"archive_sha256":sha(archive.read_bytes()),"checks":[]}
    with zipfile.ZipFile(archive) as z:
        names=z.namelist()
        sums=json.loads((ev/"portable-files.json").read_text("utf8"))
        assert len(names)==len(set(n.casefold() for n in names)) and z.testzip() is None
        assert set(names)==set(sums)
        assert all(not Path(n).anchor and '..' not in Path(n).parts and ':' not in n for n in names)
        assert [n for n in names if n.lower().endswith((".exe",".msi",".dll",".bat",".ps1",".pyd",".py"))]==["Ashenmere ASCII.exe"]
        assert all(sha(z.read(n))==h for n,h in sums.items())
        required={"LICENSE","NOTICE.md","licenses/PATENTS","licenses/CC-BY-4.0.txt",
                  "licenses/FreeType-other.txt","licenses/ffmpeg/extra.txt","licenses/mingw/runtime.txt",
                  "licenses/Inter-OFL.txt","licenses/nv-codec-headers.txt","licenses/Rust-library.html"}
        assert required <= set(names)
        for page in ("LICENSE","NOTICE.md","PATENTS"):
            assert z.read("licenses/"+page if page=="PATENTS" else page)==Path(page).read_bytes()
        assert b"This software is based in part on the work of the Independent JPEG Group." in z.read("NOTICE.md")
        assert all(b"CompuServe Incorporated" in z.read(n) for n in ("NOTICE.md","README.txt"))
        blur=z.read("licenses/crates/resvg-0.49.0/Getreuer-BSD.txt")
        assert b"gaussianiir2d.c (2011)" in blur and b"Simplified BSD License" in blur
        assert blur.endswith(Path("packaging/windows/notices/crate-getreuer.txt").read_bytes())
        graph=json.loads(z.read("licenses/crates.json"))
        for crate in graph:
            stem=crate["name"]+"-"+crate["version"]
            assert crate["selected"] and all("licenses/crates/"+stem+"/"+leaf in sums for leaf in crate["notices"])
            if "slint" in crate["name"]:
                assert crate["selected"]=="GPL-3.0-only"
        result.update(crate_count=len(graph),notice_entries=sum(n.startswith("licenses/") for n in names))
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
