# SPDX-License-Identifier: GPL-3.0-or-later
"""Send Ctrl+C only to our private hidden test console after the new movie draft appears."""
import ctypes as c
from pathlib import Path
import tempfile, signal, sys, os, subprocess, time, json
from ctypes import wintypes as w
if len(sys.argv)==1:
    startup=subprocess.STARTUPINFO()
    startup.dwFlags=subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow=0
    exit(subprocess.call([sys.executable,'-B',__file__,'--private-console'],startupinfo=startup,creationflags=subprocess.CREATE_NEW_CONSOLE,timeout=45))
signal.signal(signal.SIGINT,lambda *_:None)
api=c.WinDLL("kernel32",use_last_error=True)
pids=(w.DWORD*16)()
def console():
    n=api.GetConsoleProcessList(pids,16)
    assert 0<n<=16
    return set(pids[:n])
assert console()=={os.getpid()}
with tempfile.TemporaryDirectory() as td:
    dest=Path(td)/'existing.mp4'
    dest.write_bytes(b'prior output')
    exe=Path(os.environ['ASHEN_TEST_EXE']).resolve()
    src=Path('tests/fixtures/rotated-vfr.mp4').resolve()
    env={k:os.environ[k] for k in ('SystemRoot','WINDIR','TEMP','TMP')}
    env['PATH']=env['WINDIR']+r'\System32'
    render,encoder = os.environ.get('ASHEN_RENDERER','auto'),os.environ.get('ASHEN_ENCODER','auto')
    env.update(LOCALAPPDATA=td,APPDATA=td,USERPROFILE=td,PROGRAMDATA=td,
               ASHEN_RENDERER=render,ASHEN_ENCODER=encoder,ASHEN_PROFILE='1')
    proc=subprocess.Popen([exe,'--video',src,dest,'3840','2160'],stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,cwd=td)
    try:
        until=time.monotonic()+12
        while not any(p.stat().st_size>4096 for p in Path(td).glob('.ashenmere-*.mp4')):
            assert proc.poll() is None and time.monotonic()<until
            time.sleep(.005)
        partial=next(Path(td).glob('.ashenmere-*.mp4')).stat().st_size
        assert console()=={os.getpid(),proc.pid}
        start=time.perf_counter()
        assert api.GenerateConsoleCtrlEvent(0,0)
        out,err=proc.communicate(timeout=10)
        latency=round((time.perf_counter()-start)*1000,3)
        info=dict(exit_code=proc.returncode,stderr=err.decode('utf8','replace').strip(),ms_after_ctrl_c=latency,old_target_unchanged=dest.read_bytes()==b'prior output',drafts=len(list(Path(td).glob('.ashenmere-*'))))
        info.update(renderer_requested=render,encoder_requested=encoder,draft_bytes_at_signal=partial)
        print(info,flush=True)
        assert 'encoder_fallback' not in info['stderr']
        Path(f'.runtime/evidence/ctrl-c-{encoder}.json').write_text(json.dumps(info,indent=2),encoding='utf8')
        assert info['old_target_unchanged'] and not info['drafts'] and proc.returncode!=0 and 'Cancelled' in info['stderr'],info
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()

