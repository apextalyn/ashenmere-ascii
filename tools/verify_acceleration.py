# SPDX-License-Identifier: GPL-3.0-or-later
"""Test actual paths on a machine with Direct3D and H.264 NVENC."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import av

exe=Path(sys.argv[1]).resolve()
source=Path("tests/fixtures/rotated-vfr.mp4").resolve()
def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()
result={"binary":digest(exe)}
def run(label,src,dest,dims,render="d3d11",encoder="nvenc",ok=True):
    env={k:os.environ[k] for k in ("SystemRoot","WINDIR","TEMP","TMP")}
    env.update(LOCALAPPDATA=str(folder),APPDATA=str(folder),USERPROFILE=str(folder),PROGRAMDATA=str(folder),
               ASHEN_PROFILE="1",ASHEN_RENDERER=render,ASHEN_ENCODER=encoder,PATH=env["WINDIR"]+r"\System32")
    args=[exe,"--video",src,dest,*map(str,dims)] if dims else [exe,"--export",src,dest]
    p=subprocess.run(args,env=env,cwd=folder,capture_output=True,timeout=60)
    assert (p.returncode==0)==ok,(label,p.returncode,p.stderr)
    detail=next(json.loads(s[14:]) for s in p.stderr.decode(errors="replace").splitlines() if s.startswith("ASHEN_PROFILE "))
    result[label]=detail
    if ok:
        assert detail["renderer"]==("CPU" if render=="cpu" else "Direct3D 11"),detail
        detail["sha256"]=digest(dest)
        if dest.suffix==".mp4":
            with av.open(str(dest)) as f:
                frames=list(f.decode(video=0))
                row=f.streams.video[0]
                assert row.codec_context.name=="h264" and len(frames)==50
                assert len(f.streams.audio)==1 and f.streams.audio[0].codec_context.name=="aac"
                with av.open(str(source)) as src:
                    times=[v.pts*v.time_base for v in src.decode(video=0)]
                    assert [v.pts*v.time_base for v in frames]==[t-times[0] for t in times]
                detail.update(frames=len(frames),end=str(row.time_base*row.duration))
    print(label,detail.get("renderer"),detail.get("encoder"),p.returncode,flush=True)
    return detail

with tempfile.TemporaryDirectory() as td:
    folder=Path(td)
    video=folder/"ascii.mp4"
    a=run("forced",source,video,(320,180))
    assert a["encoder"]=="NVENC"
    b=run("unsupported_32x18",source,video,(32,18))
    assert b["encoder"].startswith("x264") and "encoder_fallback" in b
    c=run("same_size_cpu",source,video,(32,18),"cpu","cpu")
    assert b["sha256"]==c["sha256"]
    prior=digest(video)
    invalid=folder/"invalid.mp4"
    invalid.write_bytes(b"bad")
    d=run("bad_input",invalid,video,(320,180),ok=False)
    assert "encoder_fallback" not in d and prior==digest(video)
    e=run("missing_directory",source,folder/"missing"/"a.mp4",(320,180),ok=False)
    assert "encoder_fallback" not in e
    project=folder/"clip.json"
    project.write_text(json.dumps(dict(source=str(source),version=2,canvas="Custom",use_source_fps=True,
        settings=dict(width=321,height=179,columns=32,seconds=1.6,start=.13,transparent=True))),"utf8")
    for suffix in ["png","apng","gif"]:
        dest=folder/("artifact."+suffix)
        cpu=run("cpu_"+suffix,project,dest,(),"cpu","cpu")
        gpu=run("gpu_"+suffix,project,dest,())
        assert cpu["sha256"]==gpu["sha256"],suffix
    assert not list(folder.glob(".ashenmere-*"))
Path(".runtime/evidence/acceleration.json").write_text(json.dumps(result,indent=2),"utf8")
