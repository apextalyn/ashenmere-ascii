# SPDX-License-Identifier: GPL-3.0-or-later
"""End-to-end acceptance using the two actual executables and the independent reference decoder."""
from pathlib import Path
import ctypes as c
from ctypes import wintypes as w
from fractions import Fraction
from hashlib import sha256
import argparse
import json
import os
import statistics
import subprocess
import time

import av
import numpy as np
from PIL import Image
from media_fixtures import ffmpeg

ap = argparse.ArgumentParser()
ap.add_argument("baseline", type=Path)
ap.add_argument("candidate", type=Path)
ap.add_argument("--rounds",type=int,default=3)
ap.add_argument("--tag",default="exports")
ap.add_argument("--sizes",type=int,nargs="+",default=[720,1080,2160])
ap.add_argument("--modes",nargs="+",default=["baseline","cpu","auto"])
ap.add_argument("--quality",action="store_true")
args=ap.parse_args()
out=Path(".runtime/evidence")/(args.tag+".json")
out.parent.mkdir(parents=True,exist_ok=True)
root=Path(".runtime/bench").resolve()
root.mkdir(parents=True,exist_ok=True)
count=48
rate=24
modes={"baseline":("auto","auto"),"cpu":("cpu","cpu"),"gpu":("d3d11","cpu"),
       "nv":("cpu","nvenc"),"both":("d3d11","nvenc"),"auto":("auto","auto")}

class ProcessMemory(c.Structure):
    _fields_=[("cb",w.DWORD),("faults",w.DWORD),("peak",c.c_size_t),("ws",c.c_size_t),("other",c.c_size_t*6)]

class Value(c.Structure):
    _fields_=[("status",w.DWORD),("value",c.c_longlong)]

class Item(c.Structure):
    _fields_=[("name",w.LPWSTR),("value",Value)]

# Process-specific WDDM counters avoid attributing other programs' VRAM to an export.
class Memory:
    def __init__(self):
        self.pdh=c.WinDLL("pdh")
        self.q,self.counter=w.HANDLE(),w.HANDLE()
        self.enabled=not self.pdh.PdhOpenQueryW(None,0,c.byref(self.q)) and not self.pdh.PdhAddEnglishCounterW(
            self.q,r"\GPU Process Memory(*)\Dedicated Usage",0,c.byref(self.counter))
        self.peak=0
        self.n=0

    def poll(self,pid):
        if not self.enabled or self.pdh.PdhCollectQueryData(self.q):
            return
        size,num=w.DWORD(),w.DWORD()
        get=self.pdh.PdhGetFormattedCounterArrayW
        get(self.counter,1024,c.byref(size),c.byref(num),None)
        if not 0<size.value<32*1024*1024:
            return
        buf=c.create_string_buffer(size.value)
        if get(self.counter,1024,c.byref(size),c.byref(num),buf):return
        arr=c.cast(buf,c.POINTER(Item))
        values=[arr[i].value.value for i in range(num.value) if arr[i].value.status<=1 and arr[i].name.startswith(f"pid_{pid}_")]
        if values:
            self.peak=max(self.peak,sum(values))
            self.n+=1

    def close(self):
        if self.q:self.pdh.PdhCloseQuery(self.q)

def digest(path):
    with path.open("rb") as f:
        import hashlib
        return hashlib.file_digest(f,"sha256").hexdigest()

def prepare(h):
    width=h*16//9
    src=root/f"test-{h}.mp4"
    if not src.is_file():
        temp=src.with_name(f"make-{h}.mp4")
        ffmpeg("-y","-f","lavfi","-i",f"testsrc2=size={width}x{h}:rate={rate}:duration={count/rate}",
               "-f","lavfi","-i",f"anoisesrc=seed=455:sample_rate=48000:duration={count/rate}",
               "-threads","4","-c:v","libx264","-crf","17","-preset","veryfast","-pix_fmt","yuv420p",
               "-c:a","aac","-b:a","160k","-movflags","+faststart",temp)
        temp.replace(src)
    with av.open(str(src)) as f:
        assert len(f.streams.audio)==1 and f.streams.video[0].frames==count
    project=root/f"input-{h}.json"
    project.write_text(json.dumps(dict(version=2,source=src.name,canvas="Custom",export_format="MP4",
        settings=dict(width=width,height=h,columns=200,keep_audio=True),use_source_fps=True,
        timing_exact=dict(start="0",seconds="2",fps="24"))),"utf8")
    still=root/f"photo-{h}.png"
    ffmpeg("-y","-i",src,"-frames:v","1","-threads","1",still)
    view=json.loads(project.read_text("utf8"))
    view.update(source=still.name,export_format="PNG")
    (root/f"view-{h}.json").write_text(json.dumps(view),"utf8")
    return src,project

def run(h,mode,project,trial):
    binary=(args.baseline if mode=="baseline" else args.candidate).resolve()
    dest=root/f"{h}-{mode}.mp4"
    if dest.exists():dest.unlink()
    render,encoder=modes[mode]
    env=dict(os.environ,ASHEN_PROFILE="1",ASHEN_RENDERER=render,ASHEN_ENCODER=encoder)
    for key in ("USERPROFILE","LOCALAPPDATA","APPDATA"):
        env[key]=str(root)
    env["PATH"]=os.environ["WINDIR"]+r"\System32;"+os.environ["WINDIR"]
    memory=Memory()
    start=time.perf_counter()
    with subprocess.Popen([binary,"--export",project,dest],stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,cwd=root) as p:
        handle=w.HANDLE(int(p._handle))
        while True:
            try:
                p.wait(timeout=.08)
                break
            except subprocess.TimeoutExpired:
                memory.poll(p.pid)
                if time.perf_counter()-start>160:
                    p.kill()
                    raise TimeoutError(mode)
        elapsed=time.perf_counter()-start
        stdout,stderr=p.communicate()
        mem=ProcessMemory()
        assert c.windll.psapi.GetProcessMemoryInfo(handle,c.byref(mem),c.sizeof(mem))
        times=(c.c_uint64*4)()
        assert c.windll.kernel32.GetProcessTimes(handle,*(c.byref(times,i*8) for i in range(4)))
        memory.close()
    assert p.returncode==0 and stdout.strip()==b"48 frames exported",(p.returncode,stdout,stderr[-1000:])
    detail=next((json.loads(s[14:]) for s in stderr.decode(errors="replace").splitlines() if s.startswith("ASHEN_PROFILE ")),{})
    if mode!="baseline":
        assert detail and detail["renderer"]==("Direct3D 11" if mode in ["auto","gpu","both"] else "CPU"),detail
        assert detail["encoder"]==("NVENC" if mode in ["auto","nv","both"] else "x264"),detail
    data=dict(height=h,mode=mode,trial=trial,seconds=round(elapsed,6),fps=round(count/elapsed,3),
              peak_rss_mib=round(mem.peak/2**20,2),gpu_mib=round(memory.peak/2**20,2) if memory.n else None,
              gpu_samples=memory.n,cpu_seconds=round((times[2]+times[3])/1e7,4),output_bytes=dest.stat().st_size,
              sha256=digest(dest),profile=detail)
    print(h,mode,trial,"s",data["seconds"],"cpu_s",data["cpu_seconds"],"MiB",data["peak_rss_mib"],data["gpu_mib"],flush=True)
    return data

def audio(path):
    with av.open(str(path)) as f:
        a=f.streams.audio[0]
        return [(p.pts*p.time_base,sha256(bytes(p)).hexdigest()) for p in f.demux(a) if p.size]

def valid(src,dest):
    with av.open(str(dest)) as f:
        v=f.streams.video[0]
        assert v.codec_context.name=="h264" and f.streams.audio[0].codec_context.name=="aac"
        assert v.time_base*v.duration==Fraction(count,rate)
        packets=[(p.pts*p.time_base,p.dts*p.time_base,p.duration*p.time_base) for p in f.demux(v) if p.size]
        assert sorted((p,d) for p,t,d in packets)==[(Fraction(i,rate),Fraction(1,rate)) for i in range(count)]
        assert all(t<u for (_,t,_),(_,u,_) in zip(packets,packets[1:]))
    src_audio=dict(audio(src))
    copied=audio(dest)
    assert copied and all(src_audio.get(t)==payload for t,payload in copied)
    return len(copied)

def quality(h,project):
    # Same lossless PNG at exact source times. Compare both codecs to that common target.
    samples=[0,12,24,36,47]
    ref={}
    template=json.loads(project.read_text("utf8"))
    for i in samples:
        template["timing_exact"]["start"]=str(Fraction(i,rate))
        p=root/f"sample-{h}.json"
        p.write_text(json.dumps(template),"utf8")
        png=root/f"sample-{h}.png"
        subprocess.run([args.baseline,"--render",p,png],check=True,capture_output=True,timeout=60)
        ref[i]=np.array(Image.open(png).convert("RGB"))
    metrics={}
    for mode in args.modes:
        errors=[]
        with av.open(str(root/f"{h}-{mode}.mp4")) as f:
            decoded=0
            for i,frame in enumerate(f.decode(video=0)):
                decoded+=1
                assert frame.pts*frame.time_base==Fraction(i,rate)
                if i not in samples:continue
                rgb=frame.to_ndarray(format="rgb24")
                delta=rgb.astype("float32")-ref[i]
                errors.append([float(np.mean(delta**2)),float(np.mean(abs(delta)))])
        assert decoded==count and len(errors)==len(samples)
        mse,mae=np.mean(errors,axis=0)
        metrics[mode]=dict(rgb_psnr_db=float(10*np.log10(255**2/mse)),rgb_mae=float(mae),frames=samples,decoded=decoded)
        print(h,mode,metrics[mode],flush=True)
    return metrics

result=dict(method="Independent processes, same 48 frame CFR 24 fps H.264/AAC source per size, 200 columns, wall time includes startup, input/index, render, encode, audio, faststart, flush, commit and process shutdown. GPU is WDDM process dedicated bytes sampled at approximately 80 ms. RSS from Windows peak working set. Quality references lossless PNG frames from the baseline.",baseline=digest(args.baseline),candidate=digest(args.candidate),runs=[],summary=[],sources={},quality={})
def save():
    out.write_text(json.dumps(result,indent=2),"utf8")

for h in args.sizes:
    src,project=prepare(h)
    result["sources"][h]={"sha256":digest(src),"bytes":src.stat().st_size,"project":json.loads(project.read_text("utf8"))}
    for t in range(args.rounds):
        order=args.modes[t%len(args.modes):]+args.modes[:t%len(args.modes)]
        for m in order:
            row=run(h,m,project,t+1)
            row["matched_aac_packets"]=valid(src,root/f"{h}-{m}.mp4")
            result["runs"].append(row)
            save()
    for m in args.modes:
        samples=[r for r in result["runs"] if r["height"]==h and r["mode"]==m]
        summary={key:statistics.median(r[key] for r in samples if r[key] is not None) for key in ["seconds","fps","peak_rss_mib","gpu_mib","cpu_seconds","output_bytes"] if any(r[key] is not None for r in samples)}
        result["summary"].append(dict(height=h,mode=m,**summary))
    if args.quality:result["quality"][h]=quality(h,project)
    save()
