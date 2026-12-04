"""Optional H.264 hardware encoding. No driver/tool downloads or assumptions.
The bundled software encoder remains the default and fallback.
"""
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from dataclasses import dataclass
import imageio_ffmpeg

@dataclass(frozen=True)
class Encoder:
    exe: str
    codec: str
    options: tuple
    label: str

SOFTWARE_OPTIONS=('-preset','medium','-crf','16','-profile:v','high','-pix_fmt','yuv420p','-threads','4')
HARDWARE_OPTIONS=(
    ('h264_nvenc',('-preset','p7','-tune','hq','-rc','constqp','-qp','16','-profile:v','high','-pix_fmt','yuv420p'),'NVIDIA NVENC'),
    ('h264_amf',('-quality','quality','-rc','cqp','-qp_i','12','-qp_p','12','-qp_b','14','-profile:v','high','-pix_fmt','yuv420p'),'AMD AMF'),
    ('h264_qsv',('-preset','slow','-global_quality','12','-profile:v','high','-pix_fmt','nv12'),'Intel Quick Sync'),
)
def software_encoder():
    return Encoder(imageio_ffmpeg.get_ffmpeg_exe(),'libx264',SOFTWARE_OPTIONS,'CPU / libx264')

def candidates():
    # Explicit local executable, optional system installation, bundled executable.
    root=Path(sys.executable).parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[2]
    paths=[str(root/'ffmpeg.exe'),str(root/'ffmpeg'),shutil.which('ffmpeg'),imageio_ffmpeg.get_ffmpeg_exe()]
    seen=set()
    for path in paths:
        if not path or not Path(path).is_file(): continue
        path=str(Path(path).resolve())
        if path in seen: continue
        seen.add(path)
        yield path

def stop_process(proc):
    if proc.poll() is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
    proc.wait(timeout=3)


def run_probe(args,cancel=lambda:False,timeout=15):
    with tempfile.TemporaryFile() as log:
        proc=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            end=time.monotonic()+timeout
            while proc.poll() is None:
                if cancel(): raise InterruptedError('Export cancelled.')
                if time.monotonic()>end: return False,''
                time.sleep(.05)
            log.seek(0); return proc.returncode==0,log.read().decode('utf-8','replace')
        finally:
            stop_process(proc)

def probe_hardware(width,height,fps,cancel=lambda:False):
    """Check encoder availability and encode actual frames at requested size/FPS."""
    for exe in candidates():
        if cancel(): raise InterruptedError('Export cancelled.')
        try:
            ok,out=run_probe([exe,'-hide_banner','-encoders'],cancel)
        except OSError: continue
        if not ok: continue
        codecs={line.split()[1] for line in out.splitlines() if len(line.split())>=2 and line.lstrip().startswith('V')}
        for codec,opts,label in HARDWARE_OPTIONS:
            if codec not in codecs: continue
            with tempfile.TemporaryDirectory() as td:
                p=Path(td)/'probe.mp4'
                args=[exe,'-hide_banner','-loglevel','error','-y','-f','lavfi','-i',f'testsrc2=size={width}x{height}:rate={fps}', '-frames:v','4','-an','-c:v',codec,*opts,str(p)]
                try: ok,_=run_probe(args,cancel)
                except OSError: continue
                if ok and p.is_file() and p.stat().st_size>100:
                    # Verify that the resulting file really decodes.
                    try: decoded,_=run_probe([exe,'-v','error','-i',str(p),'-frames:v','4','-f','null','-'],cancel)
                    except OSError: continue
                    if decoded:
                        return Encoder(exe,codec,opts,label)
    return None
