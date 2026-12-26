// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

//! One session owns the decoder and the read lease for playback and export.
use crate::{
    animation::{self, Animation},
    media::{self, AudioSource, Encoder, VideoError, VideoReader, VideoWriter},
    platform, profile,
    project::{Input, Timing, number},
    render::{Graphics, Rendered, Renderer, Settings},
    still,
    timing::{self, Plan, Time, Timeline, ticks},
};
use image::{DynamicImage, RgbImage};
use std::{
    fs::File,
    os::windows::fs::OpenOptionsExt,
    path::Path,
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
};

pub const MOTION_FORMATS: &[&str] = &["GIF", "MP4", "APNG", "PNG", "TXT"];

pub struct Info {
    pub input: Input,
    pub size: (u32, u32),
    pub full: Timing,
    pub rate: Time,
    origin: Time,
    pub description: String,
    pub video: bool,
    pub animated: bool,
    pub has_audio: bool,
}

impl Info {
    pub fn audio_position(&self, timing: Timing, position: f64) -> (i64, i64) {
        let t = timing::add(
            timing::add(self.origin, timing.start),
            Time::new((position * 1e9).round() as i64, 1_000_000_000),
        );
        (*t.numer(), *t.denom())
    }
    pub fn formats(&self) -> &'static [&'static str] {
        if self.animated {
            MOTION_FORMATS
        } else {
            &["PNG", "TXT"]
        }
    }
}

enum Decoder {
    Image,
    Animation(Animation),
    Video {
        reader: Box<VideoReader>,
        clock: Timeline,
        origin: Time,
    },
}

impl Decoder {
    fn clock(&self) -> Option<&Timeline> {
        match self {
            Self::Image => None,
            Self::Animation(a) => Some(&a.timeline),
            Self::Video { clock, .. } => Some(clock),
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Device {
    Auto,
    Cpu,
    Gpu,
}

impl Device {
    fn enabled(self, automatic: bool) -> bool {
        self == Self::Gpu || (self == Self::Auto && automatic)
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub struct Acceleration {
    pub renderer: Device,
    pub encoder: Device,
}

impl Acceleration {
    pub fn from_env() -> Self {
        let preference = |key, gpu| match std::env::var(key).as_deref() {
            Ok("cpu") => Device::Cpu,
            Ok(v) if v == gpu => Device::Gpu,
            _ => Device::Auto,
        };
        Self {
            renderer: preference("ASHEN_RENDERER", "d3d11"),
            encoder: preference("ASHEN_ENCODER", "nvenc"),
        }
    }
}

pub struct Source {
    pub info: Arc<Info>,
    decoder: Decoder,
    current: Option<(usize, RgbImage)>,
    cancel: Arc<AtomicBool>,
    _lease: File,
    graphics: Graphics,
    pub acceleration: Acceleration,
    pub last_backend: String,
}

fn check(cancel: &AtomicBool) -> Result<(), String> {
    if cancel.load(Ordering::Relaxed) {
        Err("Cancelled".into())
    } else {
        Ok(())
    }
}

pub fn extension(path: &Path) -> String {
    path.extension()
        .unwrap_or_default()
        .to_string_lossy()
        .to_ascii_lowercase()
}

impl Source {
    pub fn open(
        path: &Path,
        cancel: Arc<AtomicBool>,
        early: Option<&dyn Fn(&RgbImage)>,
    ) -> Result<Self, String> {
        let _init = profile::span("input_open_index_us");
        let mut input = Input::open(path)?;
        let file = &input.path;
        // FILE_SHARE_READ denies replacement, truncation and writes via hard links.
        let lease = File::options()
            .read(true)
            .share_mode(1)
            .open(file)
            .map_err(|e| format!("Cannot open media. Close any writer and retry ({e})"))?;
        if !lease.metadata().map_err(|e| e.to_string())?.is_file() {
            return Err("Expected a file.".into());
        }
        check(&cancel)?;
        let ext = extension(file);
        let video = matches!(ext.as_str(), "mp4" | "mov" | "mkv" | "avi" | "webm");
        let (decoder, size, current, has_audio, preferred) = if video {
            if let Some(show) = early {
                show(&media::first_frame(file, cancel.clone())?)
            }
            let reader = VideoReader::open(file, cancel.clone())?;
            let base = Time::new(reader.time_base.0, reader.time_base.1);
            let origin = Time::new(
                reader
                    .origin
                    .checked_mul(*base.numer())
                    .ok_or("Invalid video start.")?,
                *base.denom(),
            );
            let clock = Timeline::from_ticks(&reader.pts, reader.end, base)?;
            let audio = reader.has_audio;
            let size = (reader.width, reader.height);
            (
                Decoder::Video {
                    reader: Box::new(reader),
                    clock,
                    origin,
                },
                size,
                None,
                audio,
                "MP4",
            )
        } else if animation::is_animated(file)? {
            let scratch = std::env::current_exe()
                .map_err(|e| e.to_string())?
                .with_file_name("Ashenmere Data")
                .join("Temp");
            let a = Animation::open(file, cancel.clone(), &scratch)?;
            let size = (a.width, a.height);
            let format = if matches!(ext.as_str(), "png" | "apng") {
                "APNG"
            } else {
                "GIF"
            };
            (Decoder::Animation(a), size, None, false, format)
        } else {
            let rgb = still::decode(file)?;
            (
                Decoder::Image,
                rgb.dimensions(),
                Some((0, rgb)),
                false,
                "PNG",
            )
        };
        check(&cancel)?;
        let animated = decoder.clock().is_some();
        let (w, h) = size;
        let mut description = format!("{w} × {h} px");
        let (full, rate) = if let Some(clock) = decoder.clock() {
            let count = clock.pts.len() as i64;
            let rate = Time::new(count * clock.end.denom(), *clock.end.numer());
            let cfr = video
                && clock.pts.iter().enumerate().all(|(i, &t)| {
                    *t.numer() as i128 * *rate.numer() as i128
                        == i as i128 * *t.denom() as i128 * *rate.denom() as i128
                });
            let kind = if !video {
                "Animation"
            } else if cfr {
                "CFR"
            } else {
                "VFR"
            };
            description += &format!(
                " · {kind} · {count} frames · {:.3} s · {:.3} FPS",
                number(clock.end),
                number(rate)
            );
            let full = Timing {
                start: Time::from_integer(0),
                seconds: clock.end.clamp(Time::new(1, 100), Time::from_integer(3600)),
                fps: (cfr && (1.0..=120.).contains(&number(rate))).then_some(rate),
            };
            if !input.project
                || (input.legacy
                    && cfr
                    && input.settings.start == 0.
                    && input.settings.fps == Some((number(rate) * 1e6).round() / 1e6)
                    && input.settings.seconds == number(full.seconds))
            {
                input.timing = full;
                full.apply(&mut input.settings);
            }
            (full, rate)
        } else {
            description += " · Image";
            (Timing::fields("24", "0", "5")?, Time::from_integer(24))
        };
        if !input.project {
            input.format = preferred.into()
        }
        still::canvas(&mut input.settings, &input.canvas, size)?;
        let mut info = Info {
            origin: match &decoder {
                Decoder::Video { origin, .. } => *origin,
                _ => Time::from_integer(0),
            },
            input,
            size,
            full,
            rate,
            description,
            video,
            animated,
            has_audio,
        };
        if !info.formats().contains(&info.input.format.as_str()) {
            info.input.format = preferred.into()
        }
        Ok(Self {
            info: Arc::new(info),
            decoder,
            current,
            cancel,
            _lease: lease,
            graphics: Graphics::default(),
            acceleration: Acceleration::from_env(),
            last_backend: String::new(),
        })
    }

    pub fn frame(&mut self, index: usize) -> Result<&RgbImage, String> {
        check(&self.cancel)?;
        if self.current.as_ref().is_none_or(|(i, _)| *i != index) {
            let _decode = profile::span("decode_rgb_us");
            let next = match &mut self.decoder {
                Decoder::Image => return Err("No such image frame.".into()),
                Decoder::Animation(a) => a.frame(index)?,
                Decoder::Video { reader, .. } => reader.frame(index)?,
            };
            self.current = Some((index, next));
        }
        Ok(&self.current.as_ref().unwrap().1)
    }

    pub fn draw(
        &mut self,
        index: usize,
        renderer: &Renderer,
        fit: bool,
        text: bool,
        sequence: bool,
    ) -> Result<Rendered, String> {
        self.frame(index)?;
        let (w, h) = renderer.dimensions(fit);
        // Initializing a device for a small canvas or one still usually costs more than the work.
        let accelerate = self
            .acceleration
            .renderer
            .enabled(sequence && w * h >= 450_000);
        if self.acceleration.renderer == Device::Cpu {
            self.graphics = Graphics::default();
        }
        let input = &self.current.as_ref().unwrap().1;
        let result =
            renderer.compose(input, fit, text, accelerate.then_some(&mut self.graphics))?;
        self.last_backend = if self.graphics.failure().is_some() && accelerate {
            "CPU (GPU unavailable)"
        } else {
            result.backend
        }
        .into();
        Ok(result)
    }

    pub fn plan(&self, t: Timing, ping: bool, format: &str) -> Result<Option<Plan>, String> {
        let Some(clock) = self.decoder.clock() else {
            return Ok(None);
        };
        let fps = if self.info.video && matches!(format, "gif" | "apng") {
            Some(
                t.fps.unwrap_or(
                    self.info
                        .rate
                        .clamp(Time::from_integer(1), Time::from_integer(120)),
                ),
            )
        } else {
            t.fps
        };
        Plan::new_cancellable(clock, t.start, t.seconds, fps, ping, format, &self.cancel).map(Some)
    }

    /// The displayed frame is authoritative for single-frame exports.
    pub fn export(
        &mut self,
        path: &Path,
        settings: &Settings,
        timing: Timing,
        format: &str,
        shown: Option<usize>,
        mut progress: impl FnMut(usize, usize),
    ) -> Result<usize, String> {
        if extension(path) != format && !(format == "apng" && extension(path) == "png") {
            return Err(format!("Choose a .{format} file."));
        }
        settings.validate()?;
        let info = self.info.clone();
        let cancel = self.cancel.clone();
        check(&cancel)?;
        let _export = profile::span("export_us");
        let single = matches!(format, "png" | "txt");
        let ping = settings.r#loop == "Ping-pong";
        let plan = if single && shown.is_some() {
            None
        } else {
            let _plan = profile::span("plan_us");
            self.plan(timing, ping, format)?
        };
        platform::write_cancellable(&info.input.path, path, &cancel, |draft| {
            let renderer = Renderer::new(settings, &platform::font()?)?;
            if single {
                let index = shown
                    .or_else(|| plan.as_ref().map(|p| p.frames[0].index))
                    .unwrap_or(0);
                if format == "txt" {
                    let text = renderer.text(self.frame(index)?)?;
                    self.last_backend = "CPU text".into();
                    still::write(draft, still::Output::Text(&text))?;
                } else {
                    let rendered = self.draw(index, &renderer, false, false, false)?;
                    still::write(draft, still::Output::Png(&rendered.image))?;
                }
                return Ok(1);
            }
            let plan = plan.ok_or("Choose PNG or TXT for a still image.")?;
            let total = plan.frames.len();
            match format {
                "gif" | "apng" => animation::write(
                    draft,
                    format,
                    &plan,
                    &cancel,
                    |done| progress(done, total),
                    |index| {
                        Ok(self
                            .draw(
                                index,
                                &renderer,
                                false,
                                false,
                                worth_device(settings, total),
                            )?
                            .image)
                    },
                )?,
                "mp4" => {
                    let scale = plan.timescale();
                    let start_time = info.audio_position(timing, 0.);
                    let audio = info.has_audio && settings.keep_audio && !ping;
                    let pixels = u64::from(settings.width) * u64::from(settings.height);
                    let hardware = self.acceleration.encoder.enabled(
                        total >= 6 && pixels >= 450_000 && pixels * total as u64 >= 24_000_000,
                    );
                    let selected = encode_with_retry(draft, hardware, &cancel, |encoder| {
                        let audio = audio.then_some(AudioSource {
                            path: &info.input.path,
                            start: start_time,
                        });
                        let mut writer = {
                            let _open = profile::span("encoder_open_us");
                            VideoWriter::create_with_encoder(
                                draft,
                                (settings.width, settings.height),
                                scale,
                                audio,
                                cancel.clone(),
                                encoder,
                            )?
                        };
                        let mut cache: Option<(usize, RgbImage)> = None;
                        for (i, f) in plan.frames.iter().enumerate() {
                            check(&cancel)?;
                            if cache.as_ref().is_none_or(|(k, _)| *k != f.index) {
                                // Release the previous allocation before composing a large next frame.
                                drop(cache.take());
                                let image = self
                                    .draw(
                                        f.index,
                                        &renderer,
                                        false,
                                        false,
                                        worth_device(settings, total),
                                    )?
                                    .image;
                                cache = Some((f.index, black_background(image)));
                            }
                            let start = ticks(f.start, scale);
                            {
                                let _write = profile::span("encode_audio_mux_us");
                                writer.write(
                                    &cache.as_ref().unwrap().1,
                                    start,
                                    ticks(f.end, scale) - start,
                                )?;
                            }
                            progress(i + 1, total);
                        }
                        let _finish = profile::span("drain_us");
                        writer.finish()
                    })?;
                    let label = match selected {
                        Encoder::Nvenc => "NVENC",
                        Encoder::Software if hardware => "x264 (NVENC unavailable)",
                        Encoder::Software => "x264",
                    };
                    profile::note("encoder", label);
                    self.last_backend.push_str(" · ");
                    self.last_backend.push_str(label);
                }
                _ => return Err("Choose PNG, TXT, GIF, APNG or MP4.".into()),
            }
            check(&cancel)?;
            Ok(total)
        })
    }
}

// A failed hardware bitstream cannot be continued with another encoder.
// Only the transaction's private draft may be truncated and replayed.
fn encode_with_retry(
    draft: &Path,
    hardware: bool,
    cancel: &AtomicBool,
    mut run: impl FnMut(Encoder) -> Result<(), VideoError>,
) -> Result<Encoder, String> {
    if hardware {
        check(cancel)?;
        match run(Encoder::Nvenc) {
            Ok(()) => return Ok(Encoder::Nvenc),
            Err(VideoError::Other(e)) => return Err(e),
            Err(VideoError::Nvenc(reason)) => {
                check(cancel)?;
                profile::note("encoder_fallback", &reason);
                std::fs::OpenOptions::new()
                    .write(true)
                    .truncate(true)
                    .open(draft)
                    .map_err(|e| format!("Cannot reset the temporary output ({e})"))?;
            }
        }
    }
    check(cancel)?;
    run(Encoder::Software)?;
    Ok(Encoder::Software)
}

fn worth_device(settings: &Settings, frames: usize) -> bool {
    frames >= 4
        && u64::from(settings.width) * u64::from(settings.height) * frames as u64 >= 20_000_000
}

fn black_background(image: DynamicImage) -> RgbImage {
    let (w, h) = (image.width(), image.height());
    let mut data = match image {
        DynamicImage::ImageRgba8(rgba) => {
            let mut data = rgba.into_raw();
            for i in 0..(w * h) as usize {
                let [r, g, b, a] = data[4 * i..4 * i + 4].try_into().unwrap();
                let rgb = [r, g, b].map(|v| ((u16::from(v) * a as u16 + 127) / 255) as u8);
                data[3 * i..3 * i + 3].copy_from_slice(&rgb);
            }
            data
        }
        other => other.into_rgb8().into_raw(),
    };
    let len = w as usize * h as usize * 3;
    data.truncate(len);
    data.resize(len + 64, 0);
    RgbImage::from_raw(w, h, data).unwrap()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn only_a_hardware_error_restarts_and_discards_the_incomplete_stream() {
        let dir = std::env::temp_dir();
        let file = dir.join(format!("retry-{}.mp4", std::process::id()));
        let cancel = AtomicBool::new(false);
        let source = Path::new("tests/fixtures/rotated-vfr.mp4");
        fs::write(&file, b"prior output").unwrap();
        let mut calls = Vec::new();
        let codec = platform::write_output(source, &file, |draft| {
            encode_with_retry(draft, true, &cancel, |selected| {
                calls.push(selected);
                if selected == Encoder::Nvenc {
                    fs::write(draft, b"partial hardware stream").unwrap();
                    return Err(VideoError::Nvenc("Injected failure".into()));
                }
                assert_eq!(fs::metadata(draft).unwrap().len(), 0);
                assert_eq!(fs::read(&file).unwrap(), b"prior output");
                fs::write(draft, b"complete").unwrap();
                Ok(())
            })
        })
        .unwrap();
        assert_eq!(calls, [Encoder::Nvenc, Encoder::Software]);
        assert_eq!(codec, Encoder::Software);
        for cancelled in [false, true] {
            let mut attempts = 0;
            let result = platform::write_output(source, &file, |draft| {
                encode_with_retry(draft, true, &cancel, |_| {
                    attempts += 1;
                    fs::write(draft, b"bad mux").unwrap();
                    if cancelled {
                        cancel.store(true, Ordering::Relaxed);
                        Err(VideoError::Nvenc("Device closed".into()))
                    } else {
                        Err(VideoError::Other("I/O".into()))
                    }
                })
            });
            assert_eq!(attempts, 1);
            assert_eq!(
                result.unwrap_err(),
                if cancelled { "Cancelled" } else { "I/O" }
            );
            assert_eq!(fs::read(&file).unwrap(), b"complete");
        }
        fs::remove_file(file).unwrap();
    }
}
