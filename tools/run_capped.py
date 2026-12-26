"""Run a development command with memory, timeout and scratch-space limits."""
import argparse
import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time


class Basic(c.Structure):
    _fields_ = [('per_process', c.c_int64), ('per_job', c.c_int64), ('flags', w.DWORD),
                ('minimum', c.c_size_t), ('maximum', c.c_size_t), ('active', w.DWORD),
                ('affinity', c.c_size_t), ('priority', w.DWORD), ('scheduling', w.DWORD)]


class Extended(c.Structure):
    _fields_ = [('basic', Basic), ('io', c.c_uint64 * 6), ('process_limit', c.c_size_t),
                ('job_limit', c.c_size_t), ('peak_process', c.c_size_t), ('peak_job', c.c_size_t)]


class Memory(c.Structure):
    _fields_ = [('size', w.DWORD), ('load', w.DWORD), ('total', c.c_uint64),
                ('available', c.c_uint64), ('other', c.c_uint64 * 5)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--gib', type=int, default=2)
    parser.add_argument('--heavy', action='store_true')
    parser.add_argument('--seconds', type=int, required=True)
    parser.add_argument('--gpu', action='store_true', help='monitor the NVIDIA adapter with nvidia-smi')
    parser.add_argument('--scratch', type=Path, default=Path('.runtime/tmp'))
    parser.add_argument('command', nargs=argparse.REMAINDER,
                        help='command to run, or Python arguments after --')
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not 1 <= args.gib <= (16 if args.heavy else 8) or args.seconds < 1 or not command:
        parser.error('invalid memory limit, timeout or command')
    if command[0].startswith('-'):
        command = [sys.executable, *command]

    if sys.platform not in ('win32', 'linux'):
        parser.error('the guard supports Windows and Linux')
    return run(args, command)


def windows_job(limit):
    api = c.WinDLL('kernel32', use_last_error=True)
    api.CreateJobObjectW.argtypes = [c.c_void_p, w.LPCWSTR]
    api.CreateJobObjectW.restype = w.HANDLE
    api.GetCurrentProcess.restype = w.HANDLE
    api.SetInformationJobObject.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]
    api.QueryInformationJobObject.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.c_void_p]
    api.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    api.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
    api.GlobalMemoryStatusEx.argtypes = [c.POINTER(Memory)]

    def checked(result):
        if not result:
            raise c.WinError(c.get_last_error())
        return result

    def memory():
        state = Memory()
        state.size = c.sizeof(state)
        checked(api.GlobalMemoryStatusEx(c.byref(state)))
        return state

    limits = Extended()
    limits.basic.flags = 0x200 | 0x2000  # JOB_MEMORY | KILL_ON_JOB_CLOSE
    limits.job_limit = limit
    job = checked(api.CreateJobObjectW(None, None))
    checked(api.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits)))
    # Joining before launching Python also captures the Windows venv redirector
    # and every descendant, with no create/assign race.
    checked(api.AssignProcessToJobObject(job, api.GetCurrentProcess()))

    def peak_commit(_):
        checked(api.QueryInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits), None))
        return limits.peak_job

    def host_memory():
        state = memory()
        return state.total, state.available

    return host_memory, peak_commit, lambda _: checked(api.TerminateJobObject(job, 124))


def linux_memory():
    info = dict(line.split(':', 1) for line in Path('/proc/meminfo').read_text().splitlines())
    return tuple(int(info[key].split()[0]) * 1024 for key in ('MemTotal', 'MemAvailable'))


def linux_group_rss(group):
    pages = 0
    for entry in Path('/proc').iterdir():
        if entry.name.isdecimal():
            try:
                # The command name can contain spaces and closing parentheses.
                fields = (entry / 'stat').read_bytes().rsplit(b')', 1)[1].split()
                if int(fields[2]) == group:
                    pages += int(fields[21])
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                pass
    return pages * os.sysconf('SC_PAGE_SIZE')


def kill_group(group):
    try:
        os.killpg(group, signal.SIGKILL)
    except ProcessLookupError:
        pass


def interrupt(signum, _frame):
    raise KeyboardInterrupt(signal.Signals(signum).name)


def run(args, command):
    linux = sys.platform == 'linux'
    mib = 1024**2
    limit = args.gib * 1024**3
    if linux:
        memory, group_memory, terminate = linux_memory, linux_group_rss, kill_group
    else:
        memory, group_memory, terminate = windows_job(limit)
    total, available = memory()
    peak_ram = 100 * (total - available) / total
    if peak_ram >= 85 or available - limit < total * .10:
        print('Guard: insufficient physical RAM headroom', file=sys.stderr)
        return 2
    args.scratch.mkdir(parents=True, exist_ok=True)
    scratch = str(args.scratch.resolve())
    env = dict(os.environ, TEMP=scratch, TMP=scratch, TMPDIR=scratch)
    peak_job = 0
    peak_gpu = 0
    first_gpu = 0
    initial_free = min_free = shutil.disk_usage(args.scratch).free
    smi = ['nvidia-smi', '--query-gpu=memory.used,memory.total', '--format=csv,noheader,nounits']
    next_gpu = 0
    probe = None

    def sample(now, proc=None):
        nonlocal peak_ram, peak_job, peak_gpu, first_gpu, next_gpu, min_free, probe
        total, available = memory()
        peak_ram = max(peak_ram, 100 * (total - available) / total)
        if peak_ram >= 85:
            raise RuntimeError('system RAM reached 85%')
        if linux and proc is not None:
            peak_job = max(peak_job, group_memory(proc.pid))
            if peak_job >= limit:
                raise RuntimeError('process group reached its sampled RSS limit')
        min_free = min(min_free, shutil.disk_usage(args.scratch).free)
        if min_free < 2048 * mib:
            raise RuntimeError('less than 2 GiB free on the scratch volume')
        if args.gpu and now >= next_gpu:
            # Check once before launch. A busy driver must not stall RAM and timeout checks.
            if proc is None:
                result = subprocess.check_output(smi, text=True, timeout=5)
            elif probe is None:
                probe = subprocess.Popen(smi, stdout=subprocess.PIPE, text=True)
                next_gpu = now
                return
            elif probe.poll() is None:
                if now - next_gpu >= 5:
                    raise RuntimeError('GPU monitor stopped responding')
                return
            else:
                result, _ = probe.communicate()
                if probe.returncode:
                    raise RuntimeError('GPU monitor failed')
                probe = None
            if not result.strip():
                raise RuntimeError('GPU monitor returned no memory reading')
            used, total = map(int, result.splitlines()[0].split(','))
            first_gpu = first_gpu or used
            peak_gpu = max(peak_gpu, used)
            next_gpu = now + .4
            if used >= .90 * total:
                raise RuntimeError('adapter VRAM reached 90%')

    def summary():
        metric = 'sampled process-group RSS' if linux else 'job commit'
        peak = peak_job if linux else group_memory(None)
        print(f'Guard: peak {metric} {peak / mib:.0f} MiB, system RAM {peak_ram:.1f}%, '
              f'scratch-volume free-space drop {(initial_free - min_free) / mib:.0f} MiB'
              + (f', adapter VRAM {first_gpu} -> {peak_gpu} MiB (sampled)' if args.gpu else ''), flush=True)

    metric = 'sampled process-group RSS' if linux else 'job memory'
    print(f'Guard: {args.gib} GiB {metric} limit, {args.seconds}s timeout', flush=True)
    proc = None
    if linux:
        previous_term = signal.signal(signal.SIGTERM, interrupt)
    try:
        sample(time.monotonic())
        deadline = time.monotonic() + args.seconds
        proc = subprocess.Popen(command, env=env, start_new_session=linux)
        while proc.poll() is None:
            now = time.monotonic()
            if now >= deadline:
                raise TimeoutError('time limit exceeded')
            sample(now, proc)
            time.sleep(.1)
        summary()
        return proc.returncode
    except (KeyboardInterrupt, RuntimeError, subprocess.SubprocessError, OSError) as exc:
        print(f'Guard stopped the diagnostic tree: {exc}', flush=True)
        try:
            summary()
        finally:
            if not linux:
                terminate(None)
        return 124
    finally:
        if probe is not None:
            if probe.poll() is None:
                probe.kill()
            probe.communicate()
        if linux:
            try:
                if proc is not None:
                    terminate(proc.pid)
                    proc.wait()
            finally:
                signal.signal(signal.SIGTERM, previous_term)


if __name__ == '__main__':
    raise SystemExit(main())
