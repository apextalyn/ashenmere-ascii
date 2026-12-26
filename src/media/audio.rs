// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

//! CPU monitor path. FFmpeg produces stereo PCM; WinMM only plays queued buffers.
use super::{Cancelled, cancelled, check, hold, local_path};
use std::collections::VecDeque;
use std::ffi::{c_char, c_int, c_void};
use std::path::Path;
use std::ptr;
use std::sync::{
    Arc, Mutex,
    atomic::{AtomicBool, Ordering},
    mpsc,
};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};
use windows_sys::Win32::Media::Audio::*;

const RATE: usize = 48_000;
const BLOCK: usize = RATE / 25;
const QUEUE: usize = 3;
const HEADER: u32 = size_of::<WAVEHDR>() as u32;

unsafe extern "C" {
    fn ashen_monitor_open(
        handle: *mut *mut c_void,
        path: *const c_char,
        num: i64,
        den: i64,
        cancel: Cancelled,
        flag: *mut c_void,
    ) -> c_int;
    fn ashen_monitor_read(handle: *mut c_void, samples: *mut i16, frames: c_int) -> c_int;
    fn ashen_monitor_close(handle: *mut c_void);
}

struct Pcm<'a> {
    handle: *mut c_void,
    stop: &'a AtomicBool,
    _guard: std::fs::File,
}

impl<'a> Pcm<'a> {
    fn open(path: &Path, start: (i64, i64), stop: &'a AtomicBool) -> Result<Self, String> {
        check(0, "", stop)?;
        if start.1 <= 0 {
            return Err("Invalid audio start time".into());
        }
        let mut pcm = Self {
            handle: ptr::null_mut(),
            stop,
            _guard: hold(path)?,
        };
        let path = local_path(path)?;
        // SAFETY: the decoder borrows stop through close and opens the file synchronously.
        let ret = unsafe {
            ashen_monitor_open(
                &mut pcm.handle,
                path.as_ptr(),
                start.0,
                start.1,
                cancelled,
                ptr::from_ref(stop).cast_mut().cast(),
            )
        };
        check(ret, "Open audio preview", stop)?;
        Ok(pcm)
    }

    fn read(&mut self, output: &mut [i16]) -> Result<usize, String> {
        let count = i32::try_from(output.len() / 2).map_err(|_| "PCM buffer too large")?;
        // SAFETY: each interleaved stereo frame takes exactly two i16 samples.
        let ret = unsafe { ashen_monitor_read(self.handle, output.as_mut_ptr(), count) };
        check(ret, "Decode audio preview", self.stop)?;
        Ok(ret as usize)
    }
}

impl Drop for Pcm<'_> {
    fn drop(&mut self) {
        // SAFETY: accepts null, including after a partial open.
        unsafe { ashen_monitor_close(self.handle) }
    }
}

struct Block {
    header: WAVEHDR,
    samples: [i16; 2 * BLOCK],
}

struct Output {
    device: HWAVEOUT,
    pending: VecDeque<*mut Block>,
}

fn device_error(code: u32) -> String {
    format!("Audio preview is unavailable (WinMM {code}). Check the output device.")
}

impl Output {
    fn open() -> Result<Self, String> {
        let format = WAVEFORMATEX {
            wFormatTag: WAVE_FORMAT_PCM as u16,
            nChannels: 2,
            nSamplesPerSec: RATE as u32,
            nAvgBytesPerSec: 4 * RATE as u32,
            nBlockAlign: 4,
            wBitsPerSample: 16,
            cbSize: 0,
        };
        let mut device = ptr::null_mut();
        // SAFETY: WinMM copies the format during open; no callbacks or volume changes.
        let code = unsafe { waveOutOpen(&mut device, WAVE_MAPPER, &format, 0, 0, CALLBACK_NULL) };
        if code != 0 {
            return Err(device_error(code));
        }
        Ok(Self {
            device,
            pending: VecDeque::with_capacity(QUEUE),
        })
    }

    fn queue(&mut self, mut block: Box<Block>, count: usize) -> Result<(), String> {
        block.header = WAVEHDR {
            lpData: block.samples.as_mut_ptr().cast(),
            dwBufferLength: (count * 4) as u32,
            ..WAVEHDR::default()
        };
        // SAFETY: keep the allocation stable until WinMM releases both header and samples.
        unsafe {
            let code = waveOutPrepareHeader(self.device, &mut block.header, HEADER);
            if code != 0 {
                return Err(device_error(code));
            }
            let raw = Box::into_raw(block);
            self.pending.push_back(raw);
            let code = waveOutWrite(self.device, &raw mut (*raw).header, HEADER);
            if code != 0 {
                return Err(device_error(code));
            }
        }
        Ok(())
    }

    fn reclaim(&mut self) -> Result<Option<Box<Block>>, String> {
        let Some(&raw) = self.pending.front() else {
            return Ok(None);
        };
        // SAFETY: only reconstruct a Box after the driver has returned the buffer.
        unsafe {
            match waveOutUnprepareHeader(self.device, &raw mut (*raw).header, HEADER) {
                0 => {
                    self.pending.pop_front();
                    Ok(Some(Box::from_raw(raw)))
                }
                WAVERR_STILLPLAYING => Ok(None),
                code => Err(device_error(code)),
            }
        }
    }
}

impl Drop for Output {
    fn drop(&mut self) {
        // SAFETY: reset stops this instance and returns all outstanding buffers.
        unsafe {
            waveOutReset(self.device);
        }
        while let Ok(Some(_)) = self.reclaim() {}
        // Never free a block still held by a failed device driver.
        unsafe {
            waveOutClose(self.device);
        }
    }
}

fn play(
    path: &Path,
    start: (i64, i64),
    duration: f64,
    requested: Instant,
    stop: &AtomicBool,
) -> Result<(), String> {
    let mut pcm = Pcm::open(path, start, stop)?;
    let mut output = Output::open()?;
    let mut remaining = (duration * RATE as f64).round() as usize;
    let mut skip = ((requested.elapsed().as_secs_f64() * RATE as f64) as usize).min(remaining);
    let mut ready = Instant::now();
    while !stop.load(Ordering::Relaxed) {
        let mut block = if output.pending.len() == QUEUE || remaining == 0 {
            if output.pending.is_empty() {
                break;
            }
            let Some(buffer) = output.reclaim()? else {
                if ready.elapsed() > Duration::from_secs(3) {
                    return Err("Audio output stopped responding.".into());
                }
                thread::park_timeout(Duration::from_millis(4));
                continue;
            };
            if remaining == 0 {
                continue;
            }
            buffer
        } else {
            Box::new(Block {
                header: WAVEHDR::default(),
                samples: [0; 2 * BLOCK],
            })
        };
        while skip > 0 {
            let n = pcm.read(&mut block.samples[..2 * skip.min(BLOCK)])?;
            if n == 0 {
                return Ok(());
            }
            remaining -= n;
            skip -= n;
        }
        let count = pcm.read(&mut block.samples[..2 * remaining.min(BLOCK)])?;
        if count == 0 {
            remaining = 0;
            continue;
        }
        output.queue(block, count)?;
        remaining -= count;
        ready = Instant::now();
    }
    Ok(())
}

static STOPPING: Mutex<Vec<JoinHandle<()>>> = Mutex::new(Vec::new());
static ACTIVE: Mutex<()> = Mutex::new(());

pub struct Monitor {
    stop: Arc<AtomicBool>,
    worker: Option<JoinHandle<()>>,
    errors: mpsc::Receiver<String>,
}

impl Monitor {
    /// Start only on unmuted playback. The start time includes the video origin.
    pub fn play(path: &Path, start: (i64, i64), duration: f64) -> Result<Self, String> {
        if start.1 <= 0 || !duration.is_finite() || duration <= 0.0 || duration > 7200.0 {
            return Err("Invalid audio preview interval.".into());
        }
        let path = path.to_owned();
        let stop = Arc::new(AtomicBool::new(false));
        let flag = stop.clone();
        let (tx, errors) = mpsc::channel();
        let requested = Instant::now();
        let worker = thread::Builder::new()
            .name("audio-preview".into())
            .spawn(move || {
                // A seek can start a new monitor while the previous device is being reset.
                let _active = ACTIVE.lock().unwrap_or_else(|e| e.into_inner());
                if let Err(message) = play(&path, start, duration, requested, &flag)
                    && !flag.load(Ordering::Relaxed)
                {
                    let _ = tx.send(message);
                }
            })
            .map_err(|e| format!("Cannot start audio preview ({e})"))?;
        Ok(Self {
            stop,
            worker: Some(worker),
            errors,
        })
    }

    pub fn error(&self) -> Option<String> {
        self.errors.try_recv().ok()
    }

    /// Call after dropping the current monitor, once the GUI has exited.
    pub fn shutdown() {
        let workers = std::mem::take(&mut *STOPPING.lock().unwrap());
        for handle in workers {
            let _ = handle.join();
        }
    }
}

impl Drop for Monitor {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::Relaxed);
        if let Some(worker) = self.worker.take() {
            worker.thread().unpark();
            let mut list = STOPPING.lock().unwrap();
            list.retain(|handle| !handle.is_finished());
            list.push(worker);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn offline_pcm_seek_matches_continuous_decode() {
        let flag = AtomicBool::new(false);
        let path = Path::new("tests/fixtures/rotated-vfr.mp4");
        let mut stream = Pcm::open(path, (0, 1), &flag).unwrap();
        let mut audio = vec![0; 2 * (RATE / 2 + BLOCK)];
        assert_eq!(stream.read(&mut audio).unwrap(), RATE / 2 + BLOCK);
        let mut cut = Pcm::open(path, (1, 2), &flag).unwrap();
        let mut samples = [0; 2 * BLOCK];
        assert_eq!(cut.read(&mut samples).unwrap(), BLOCK);
        assert!(samples.iter().any(|&v| v != 0));
        assert!(audio[RATE..] == samples);
        flag.store(true, Ordering::Relaxed);
        assert_eq!(cut.read(&mut samples).unwrap_err(), "Cancelled");
    }
}
