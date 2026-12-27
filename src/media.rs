// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

//! Local FFmpeg streams. The editor and exporter share the same presentation index.

mod audio;
pub use audio::Monitor;

use crate::{platform, timing::MAX_MP4_TICKS};
use image::{RgbImage, imageops};
use std::ffi::{CStr, CString, c_char, c_int, c_void};
use std::fs::File;
use std::io::{self, Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};
use std::ptr;
use std::sync::{
    Arc,
    atomic::{AtomicBool, Ordering},
};

#[derive(Default)]
#[repr(C)]
struct Info {
    start: i64,
    duration: i64,
    count: i64,
    num: i32,
    den: i32,
    fps_num: i32,
    fps_den: i32,
    avi: i32,
    has_audio: i32,
    matroska: i32,
}

#[derive(Default)]
#[repr(C)]
struct Frame {
    pts: i64,
    duration: i64,
    width: i32,
    height: i32,
    turn: i32,
}

type Cancelled = unsafe extern "C" fn(*mut c_void) -> c_int;

unsafe extern "C" {
    fn ashen_reader_open(
        handle: *mut *mut c_void,
        path: *const c_char,
        cancel: Cancelled,
        flag: *mut c_void,
        info: *mut Info,
    ) -> c_int;
    fn ashen_reader_close(handle: *mut c_void);
    fn ashen_reader_index(
        handle: *mut c_void,
        pts: *mut i64,
        count: usize,
        tail: *mut i64,
    ) -> c_int;
    fn ashen_reader_next(handle: *mut c_void, frame: *mut Frame) -> c_int;
    fn ashen_reader_seek(handle: *mut c_void, pts: i64) -> c_int;
    fn ashen_reader_rgb(
        handle: *mut c_void,
        frame: *const Frame,
        pixels: *mut u8,
        capacity: usize,
    ) -> c_int;
    fn ashen_writer_open(
        handle: *mut *mut c_void,
        path: *const c_char,
        width: c_int,
        height: c_int,
        scale: c_int,
        audio: *const c_char,
        start_num: i64,
        start_den: i64,
        cancel: Cancelled,
        flag: *mut c_void,
        nvenc: c_int,
    ) -> c_int;
    fn ashen_writer_nvenc_failed(handle: *const c_void) -> c_int;
    fn ashen_writer_frame(
        handle: *mut c_void,
        rgb: *const u8,
        bytes: usize,
        pts: i64,
        duration: i64,
    ) -> c_int;
    fn ashen_writer_finish(handle: *mut c_void, end: i64) -> c_int;
    fn ashen_writer_close(handle: *mut c_void);
    fn av_strerror(err: c_int, text: *mut c_char, size: usize) -> c_int;
    fn av_log_set_level(level: c_int);
    fn av_version_info() -> *const c_char;
    fn avcodec_version() -> u32;
    fn avcodec_configuration() -> *const c_char;
    fn avcodec_license() -> *const c_char;
}

/// Set the process-wide FFmpeg log level before starting any decoder threads.
pub fn initialize() {
    // SAFETY: the application calls this once, on startup. 24 is AV_LOG_WARNING.
    unsafe {
        av_log_set_level(24);
    }
}

pub fn configuration() -> String {
    // SAFETY: FFmpeg provides immutable static NUL-terminated version and build strings.
    unsafe {
        let v = avcodec_version();
        format!(
            "FFmpeg {} / libavcodec {}.{}.{} / {}\n{}",
            CStr::from_ptr(av_version_info()).to_string_lossy(),
            v >> 16,
            (v >> 8) & 255,
            v & 255,
            CStr::from_ptr(avcodec_license()).to_string_lossy(),
            CStr::from_ptr(avcodec_configuration()).to_string_lossy()
        )
    }
}

unsafe extern "C" fn cancelled(flag: *mut c_void) -> c_int {
    // SAFETY: each owner keeps its Arc alive through native cleanup.
    unsafe { (*flag.cast::<AtomicBool>()).load(Ordering::Relaxed).into() }
}

fn check(status: c_int, stage: &str, cancel: &AtomicBool) -> Result<(), String> {
    if cancel.load(Ordering::Relaxed) {
        return Err("Cancelled".into());
    }
    if status < 0 {
        let mut buf = [0; 128];
        // SAFETY: av_strerror writes a bounded NUL-terminated message.
        let reason = unsafe {
            av_strerror(status, buf.as_mut_ptr(), buf.len());
            CStr::from_ptr(buf.as_ptr()).to_string_lossy()
        };
        return Err(format!("{stage}: {reason}"));
    }
    Ok(())
}

fn local_path(path: &Path) -> Result<CString, String> {
    let path = std::path::absolute(path).map_err(|e| e.to_string())?;
    CString::new(path.to_str().ok_or("Unsupported media path encoding")?)
        .map_err(|_| "Invalid media path".into())
}

// Some demuxers recover a truncated file as a shorter, apparently valid clip.
// Check only explicit outer lengths. Streaming files may have no declared end.
fn outer_size(header: &[u8; 16]) -> Option<u64> {
    match &header[..4] {
        b"RIFF" if matches!(&header[8..12], b"AVI " | b"AVIX") => {
            let size = u32::from_le_bytes(header[4..8].try_into().unwrap());
            (size != 0 && size != u32::MAX).then_some(8 + u64::from(size))
        }
        // EBML header and Matroska/WebM Segment. An all-ones VINT means unknown size.
        b"\x1a\x45\xdf\xa3" | b"\x18\x53\x80\x67" => {
            let width = header[4].leading_zeros() + 1;
            if width > 8 {
                return None;
            }
            let value = u64::from_be_bytes(header[4..12].try_into().unwrap()) >> (64 - 8 * width);
            let mask = (1_u64 << (7 * width)) - 1;
            let size = value & mask;
            (size != mask).then_some(4 + u64::from(width) + size)
        }
        _ => match &header[4..8] {
            b"ftyp" | b"free" | b"wide" | b"skip" | b"moov" | b"moof" | b"mdat" | b"sidx" => {
                match u32::from_be_bytes(header[..4].try_into().unwrap()) {
                    1 => {
                        let size = u64::from_be_bytes(header[8..].try_into().unwrap());
                        (size >= 16).then_some(size)
                    }
                    size @ 8.. => Some(u64::from(size)),
                    _ => None,
                }
            }
            _ => None,
        },
    }
}

fn check_extent(file: &mut File) -> io::Result<()> {
    let length = file.metadata()?.len();
    let mut offset = 0;
    let mut header = [0; 16];
    // Keep the first preview cheap even for a heavily fragmented MP4.
    for _ in 0..64 {
        if length - offset < 16 {
            break;
        }
        file.seek(SeekFrom::Start(offset))?;
        file.read_exact(&mut header)?;
        let Some(size) = outer_size(&header) else {
            break;
        };
        if size > length - offset {
            return Err(io::Error::new(
                io::ErrorKind::UnexpectedEof,
                "Incomplete media file",
            ));
        }
        offset += size;
    }
    Ok(())
}

fn hold(path: &Path) -> Result<File, String> {
    let mut options = File::options();
    options.read(true);
    #[cfg(windows)]
    {
        use std::os::windows::fs::OpenOptionsExt;
        // Keep the index, seeks and audio decoder pinned to the same file.
        options.share_mode(1);
    }
    let mut file = options
        .open(path)
        .map_err(|e| format!("Cannot hold media for reading ({e})"))?;
    check_extent(&mut file).map_err(|e| format!("Read media header: {e}"))?;
    Ok(file)
}

struct Decoder {
    handle: *mut c_void,
    info: Info,
    frame: Frame,
    cancel: Arc<AtomicBool>,
    _guard: File,
}

// SAFETY: the decoder is exclusively owned. Its only callback reads a stable atomic.
unsafe impl Send for Decoder {}

impl Drop for Decoder {
    fn drop(&mut self) {
        // SAFETY: close accepts null and partially initialized decoders.
        unsafe { ashen_reader_close(self.handle) };
    }
}

impl Decoder {
    fn open(path: &Path, cancel: Arc<AtomicBool>) -> Result<Self, String> {
        check(0, "", &cancel)?;
        let mut d = Self {
            handle: ptr::null_mut(),
            info: Info::default(),
            frame: Frame::default(),
            cancel,
            _guard: hold(path)?,
        };
        let path = local_path(path)?;
        // SAFETY: the native handle owns all buffers and copies the path before returning.
        let ret = unsafe {
            ashen_reader_open(
                &mut d.handle,
                path.as_ptr(),
                cancelled,
                Arc::as_ptr(&d.cancel).cast_mut().cast(),
                &mut d.info,
            )
        };
        check(ret, "Open video", &d.cancel)?;
        Ok(d)
    }

    fn next(&mut self) -> Result<bool, String> {
        // SAFETY: the handle is live and no previous RGB view escapes rgb().
        let ret = unsafe { ashen_reader_next(self.handle, &mut self.frame) };
        check(ret, "Decode video", &self.cancel)?;
        Ok(ret > 0)
    }

    fn rgb(&mut self) -> Result<RgbImage, String> {
        let f = &self.frame;
        if f.width <= 0 || f.height <= 0 || i64::from(f.width) * i64::from(f.height) > 8192 * 4320 {
            return Err("Invalid decoded RGB dimensions".into());
        }
        let (w, h) = (f.width as u32, f.height as u32);
        let len = w as usize * h as usize * 3;
        // FFmpeg may require extra tail padding. Expose only actual RGB bytes to the renderer.
        let mut pixels = vec![0u8; len + 64];
        // SAFETY: native scaling writes to this checked buffer synchronously and never retains it.
        let ret = unsafe { ashen_reader_rgb(self.handle, f, pixels.as_mut_ptr(), pixels.len()) };
        check(ret, "Convert video to RGB", &self.cancel)?;
        pixels.truncate(len);
        let mut image = RgbImage::from_raw(w, h, pixels).ok_or("Invalid RGB frame")?;
        let mut pixels = match f.turn & 3 {
            0 => image,
            1 => imageops::rotate270(&image),
            2 => {
                imageops::rotate180_in_place(&mut image);
                image
            }
            _ => imageops::rotate90(&image),
        };
        if f.turn & 4 != 0 {
            imageops::flip_horizontal_in_place(&mut pixels);
        }
        Ok(pixels)
    }
}

pub fn first_frame(input: &Path, cancel: Arc<AtomicBool>) -> Result<RgbImage, String> {
    let mut d = Decoder::open(input, cancel)?;
    if !d.next()? {
        return Err("No video frame".into());
    }
    d.rgb()
}

pub struct VideoReader {
    pub width: u32,
    pub height: u32,
    /// Relative presentation ticks, excluding the terminal edge.
    pub pts: Vec<i64>,
    pub end: i64,
    pub time_base: (i64, i64),
    pub origin: i64,
    pub has_audio: bool,
    path: PathBuf,
    decoder: Decoder,
    // Empty when zero-based presentation ticks are already the original seek timestamps.
    raw: Vec<i64>,
    current: Option<usize>,
}

// A coarse Matroska clock can represent 30000/1001 fps as alternating 33/34 ms.
// Recover the exact rate only if every presentation edge agrees within half a tick.
fn coarse_step(info: &Info, pts: &[i64], end: i64) -> Option<(i64, i64)> {
    if info.matroska == 0 || info.fps_num <= 0 || info.fps_den <= 0 || pts.len() < 2 {
        return None;
    }
    let period = i128::from(info.fps_den) * i128::from(info.den);
    let scale = i128::from(info.fps_num) * i128::from(info.num);
    if period <= scale || period % scale == 0 {
        return None;
    }
    if pts
        .iter()
        .enumerate()
        .any(|(i, &t)| (i128::from(t) * scale - i as i128 * period).abs() > scale / 2)
        || (i128::from(end) * scale - pts.len() as i128 * period).abs() > scale
    {
        return None;
    }
    let (mut a, mut b) = (period, scale);
    while b != 0 {
        (a, b) = (b, a % b);
    }
    Some(((period / a) as i64, (scale / a) as i64))
}

const INDEX_LIMIT: usize = 4_194_304;

fn unambiguous(pts: &[i64], first: i64) -> bool {
    first != i64::MIN && pts.first() == Some(&first) && pts.windows(2).all(|p| p[0] < p[1])
}

impl VideoReader {
    pub fn open(path: &Path, cancel: Arc<AtomicBool>) -> Result<Self, String> {
        let mut d = Decoder::open(path, cancel)?;
        if d.info.avi == 0 && d.info.count > INDEX_LIMIT as i64 {
            return Err("Video exceeds the frame index budget".into());
        }
        if !d.next()? {
            return Err("No video frame".into());
        }
        let size = if d.frame.turn % 2 != 0 {
            (d.frame.height, d.frame.width)
        } else {
            (d.frame.width, d.frame.height)
        };
        let mut raw = Vec::new();
        let mut last_duration = 0;
        if d.info.avi == 0 && d.info.count > 0 {
            raw.resize(d.info.count as usize, 0i64);
            // SAFETY: the demuxer writes at most raw.len() timestamps and keeps no pointers.
            let ret = unsafe {
                ashen_reader_index(d.handle, raw.as_mut_ptr(), raw.len(), &mut last_duration)
            };
            check(ret, "Inspect video timestamps", &d.cancel)?;
            if ret == 1 {
                raw.sort_unstable();
            }
            if ret != 1 || !unambiguous(&raw, d.frame.pts) {
                raw.clear();
            }
        }
        let current = if raw.is_empty() {
            loop {
                if raw.len() >= INDEX_LIMIT {
                    return Err("Video exceeds the frame index budget".into());
                }
                // AVI stream ticks represent decode order. Use the decoder's display order for B-frames.
                let stamp = if d.info.avi != 0 {
                    raw.len() as i64
                } else {
                    d.frame.pts
                };
                if stamp == i64::MIN || raw.last().is_some_and(|&prev| stamp <= prev) {
                    return Err("Video has missing or unordered presentation times".into());
                }
                raw.push(stamp);
                last_duration = d.frame.duration;
                if !d.next()? {
                    break;
                }
            }
            None
        } else {
            Some(0)
        };
        let first = raw[0];
        check(0, "", &d.cancel)?;
        let info = &d.info;
        if info.count > 0 && info.count != raw.len() as i64 && info.avi == 0 {
            return Err("Video frame count differs from the stream index".into());
        }
        let bad = "Video clock exceeds supported precision";
        let mut pts = if first == 0 {
            std::mem::take(&mut raw)
        } else {
            raw.iter()
                .map(|t| t.checked_sub(first).ok_or(bad))
                .collect::<Result<Vec<_>, _>>()?
        };
        let last = pts[pts.len() - 1];
        let mut origin = if info.avi != 0 {
            info.start.max(0)
        } else {
            first
        };
        let mut time_base = (i64::from(info.num), i64::from(info.den));
        let mut end = if info.avi != 0 {
            pts.len() as i64
        } else {
            let duration = if info.start == i64::MIN {
                info.duration
            } else {
                info.start
                    .saturating_add(info.duration)
                    .saturating_sub(origin)
            };
            if duration > last {
                duration
            } else if last_duration > 0 {
                last.checked_add(last_duration).ok_or(bad)?
            } else if pts.len() > 1 {
                last.checked_add(last - pts[pts.len() - 2]).ok_or(bad)?
            } else {
                return Err("Missing video duration".into());
            }
        };
        if let Some((step, factor)) = coarse_step(info, &pts, end) {
            if raw.is_empty() {
                raw = pts.clone();
            }
            end = step.checked_mul(pts.len() as i64).ok_or(bad)?;
            origin = origin.checked_mul(factor).ok_or(bad)?;
            time_base.1 = time_base.1.checked_mul(factor).ok_or(bad)?;
            for (i, t) in pts.iter_mut().enumerate() {
                *t = i as i64 * step;
            }
        }
        Ok(Self {
            width: size.0 as u32,
            height: size.1 as u32,
            pts,
            end,
            time_base,
            origin,
            has_audio: info.has_audio != 0,
            path: path.to_owned(),
            decoder: d,
            raw,
            current,
        })
    }

    fn position(&mut self, index: usize) -> Result<(), String> {
        let stamps = if self.raw.is_empty() {
            &self.pts
        } else {
            &self.raw
        };
        let target = *stamps.get(index).ok_or("Frame is outside the video")?;
        let d = &mut self.decoder;
        check(0, "", &d.cancel)?;
        let last = self.current.take();
        if let Some(previous) = last.filter(|&i| i <= index && index - i <= 48) {
            for &expected in &stamps[previous + 1..index + 1] {
                if !d.next()? {
                    return Err("Unexpected end of video".into());
                }
                if d.info.avi == 0 && d.frame.pts != expected {
                    return Err("Decoded video does not match the presentation index".into());
                }
            }
            if d.info.avi != 0 || d.frame.pts == target {
                return Ok(());
            }
        } else if d.info.avi == 0 {
            // SAFETY: seek only mutates this decoder. Verify its displayed PTS after decoding.
            if unsafe { ashen_reader_seek(d.handle, target) } >= 0 {
                while let Ok(true) = d.next() {
                    if d.frame.pts == target {
                        return Ok(());
                    }
                    if d.frame.pts > target {
                        break;
                    }
                }
            }
        }
        // Some containers have no usable seek index. Never substitute a nearby frame.
        *d = Decoder::open(&self.path, d.cancel.clone())?;
        for _ in 0..=index {
            if !d.next()? {
                return Err("Unexpected end of video".into());
            }
        }
        if d.info.avi == 0 && d.frame.pts != target {
            return Err("Frame timestamp changed".into());
        }
        Ok(())
    }

    pub fn frame(&mut self, index: usize) -> Result<RgbImage, String> {
        self.position(index)?;
        let image = self.decoder.rgb()?;
        self.current = Some(index);
        Ok(image)
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Encoder {
    Software,
    Nvenc,
}

#[derive(Debug)]
pub enum VideoError {
    Nvenc(String),
    Other(String),
}

impl std::fmt::Display for VideoError {
    fn fmt(&self, out: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Nvenc(message) => write!(out, "NVENC: {message}"),
            Self::Other(message) => out.write_str(message),
        }
    }
}

impl std::error::Error for VideoError {}

impl From<String> for VideoError {
    fn from(message: String) -> Self {
        Self::Other(message)
    }
}

impl From<&str> for VideoError {
    fn from(message: &str) -> Self {
        Self::Other(message.into())
    }
}

impl From<VideoError> for String {
    fn from(error: VideoError) -> Self {
        error.to_string()
    }
}

#[derive(Clone, Copy)]
pub struct AudioSource<'a> {
    pub path: &'a Path,
    /// Absolute source time as a rational number of seconds (video origin + trim).
    pub start: (i64, i64),
}

/// Writes only a private draft. The caller commits it with platform::write_output.
pub struct VideoWriter {
    handle: *mut c_void,
    size: (u32, u32),
    end: i64,
    directory: PathBuf,
    frames: u64,
    cancel: Arc<AtomicBool>,
    _guard: Option<File>,
}

impl Drop for VideoWriter {
    fn drop(&mut self) {
        // SAFETY: close accepts null and partially initialized writers.
        unsafe { ashen_writer_close(self.handle) };
    }
}

impl VideoWriter {
    fn status(&self, ret: i32, stage: &str) -> Result<(), VideoError> {
        check(ret, stage, &self.cancel).map_err(|message| {
            // SAFETY: null and partial handles are valid before the first frame.
            if ret < 0
                && !self.cancel.load(Ordering::Relaxed)
                && unsafe { ashen_writer_nvenc_failed(self.handle) } != 0
            {
                VideoError::Nvenc(message)
            } else {
                VideoError::Other(message)
            }
        })
    }

    pub fn create(
        draft: &Path,
        size: (u32, u32),
        timescale: u32,
        audio: Option<AudioSource<'_>>,
        cancel: Arc<AtomicBool>,
    ) -> Result<Self, String> {
        Self::create_with_encoder(draft, size, timescale, audio, cancel, Encoder::Software)
            .map_err(Into::into)
    }

    pub fn create_with_encoder(
        draft: &Path,
        size: (u32, u32),
        timescale: u32,
        audio: Option<AudioSource<'_>>,
        cancel: Arc<AtomicBool>,
        encoder: Encoder,
    ) -> Result<Self, VideoError> {
        check(0, "", &cancel)?;
        let (w, h) = size;
        if !(1..=4096).contains(&w) || !(1..=4096).contains(&h) || w * h > 8_847_360 {
            return Err("MP4 canvas exceeds the rendering limits".into());
        }
        if !(1..=1_000_000_000).contains(&timescale) {
            return Err("Invalid MP4 timescale".into());
        }
        if draft.try_exists().map_err(|e| e.to_string())?
            && draft.metadata().map_err(|e| e.to_string())?.len() != 0
        {
            return Err(
                "Refusing to overwrite an existing MP4 outside the output transaction".into(),
            );
        }
        let directory = draft.parent().unwrap_or(Path::new(".")).to_owned();
        platform::require_space(&directory, 0)?;
        let path = local_path(draft)?;
        let (num, den) = audio.as_ref().map_or((0, 1), |s| s.start);
        if den <= 0 {
            return Err("Invalid audio start time".into());
        }
        let mut writer = Self {
            handle: ptr::null_mut(),
            size,
            end: 0,
            directory,
            frames: 0,
            cancel,
            _guard: audio.as_ref().map(|s| hold(s.path)).transpose()?,
        };
        let audio = audio.map(|s| local_path(s.path)).transpose()?;
        // SAFETY: FFmpeg opens the files synchronously and the cancellation Arc outlives the handle.
        let ret = unsafe {
            ashen_writer_open(
                &mut writer.handle,
                path.as_ptr(),
                w as i32,
                h as i32,
                timescale as i32,
                audio.as_ref().map_or(ptr::null(), |s| s.as_ptr()),
                num,
                den,
                cancelled,
                Arc::as_ptr(&writer.cancel).cast_mut().cast(),
                (encoder == Encoder::Nvenc).into(),
            )
        };
        writer.status(ret, "Open MP4 or source audio")?;
        Ok(writer)
    }

    /// Intervals must be contiguous. Odd canvases are padded black for H.264 4:2:0.
    pub fn write(&mut self, image: &RgbImage, pts: i64, duration: i64) -> Result<(), VideoError> {
        check(0, "", &self.cancel)?;
        if image.dimensions() != self.size {
            return Err("Rendered frame does not match the MP4 canvas".into());
        }
        if duration > MAX_MP4_TICKS {
            return Err("The frame is too long for the MP4 timescale.".into());
        }
        if pts != self.end || duration <= 0 {
            return Err("MP4 requires contiguous, positive frame intervals".into());
        }
        let end = pts.checked_add(duration).ok_or("MP4 duration overflow")?;
        if self.frames.is_multiple_of(32) {
            platform::require_space(
                &self.directory,
                u64::from(self.size.0) * u64::from(self.size.1) * 3,
            )?;
        }
        // SAFETY: a packed RGB24 image of the checked size remains live through this call.
        let ret = unsafe {
            ashen_writer_frame(
                self.handle,
                image.as_ptr(),
                image.as_raw().len(),
                pts,
                duration,
            )
        };
        self.status(ret, "Encode H.264 or audio")?;
        self.end = end;
        self.frames += 1;
        Ok(())
    }

    pub fn finish(self) -> Result<(), VideoError> {
        check(0, "", &self.cancel)?;
        platform::require_space(&self.directory, self.frames.saturating_mul(64))?;
        // SAFETY: the live writer is consumed and will be closed even on error.
        let ret = unsafe { ashen_writer_finish(self.handle, self.end) };
        self.status(ret, "Finalize MP4")
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn declared_outer_lengths_allow_open_ended_media() {
        let mut riff = *b"RIFF\x1c\0\0\0AVI LIST";
        assert_eq!(outer_size(&riff), Some(36));
        riff[4..8].fill(0xff);
        assert_eq!(outer_size(&riff), None);
        let mut segment = *b"\x18\x53\x80\x67\x01\0\0\0\0\0\x01\x02data";
        assert_eq!(outer_size(&segment), Some(12 + 258));
        segment[4..12].fill(0xff);
        segment[4] = 1;
        assert_eq!(outer_size(&segment), None);
        assert_eq!(outer_size(b"\0\0\0\0mdat12345678"), None);
        assert_eq!(
            outer_size(b"\0\0\0\x01mdat\0\0\0\x01\0\0\0\0"),
            Some(1 << 32)
        );
    }

    #[test]
    fn native_encoder_matches_the_distribution_contract() {
        let flags = configuration();
        assert!(flags.contains("GPL version 3 or later"), "{flags}");
        assert!(flags.contains("--enable-libx264"), "{flags}");
        assert!(!flags.contains("--enable-nonfree"), "{flags}");
    }

    #[test]
    fn ambiguous_container_stamps_require_a_decode_scan() {
        assert!(unambiguous(&[10, 12, 22], 10));
        assert!(!unambiguous(&[10, 10, 22], 10));
        assert!(!unambiguous(&[10, 12, 9], 10));
        assert!(!unambiguous(&[i64::MIN, 10], i64::MIN));
        assert!(!unambiguous(&[7, 10], 10));
    }

    #[test]
    fn recover_fractional_rate_only_for_verified_cfr() {
        let info = Info {
            num: 1,
            den: 1000,
            fps_num: 30000,
            fps_den: 1001,
            matroska: 1,
            ..Info::default()
        };
        assert_eq!(coarse_step(&info, &[0, 33, 67, 100], 133), Some((1001, 30)));
        assert_eq!(coarse_step(&info, &[0, 33, 68, 100], 133), None);
        assert_eq!(coarse_step(&info, &[0, 33, 67, 100], 220), None);
    }
}
