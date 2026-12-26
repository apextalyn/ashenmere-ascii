// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

#[cfg(test)]
mod tests;
mod worker;

use ashenmere_ascii::{
    platform,
    project::{Timing, number, parse_time},
    render::Settings,
    source::{Acceleration, Device, Info},
    still,
    timing::Plan,
};
use image::RgbaImage;
use std::{
    path::{Path, PathBuf},
    sync::Arc,
    time::Instant,
};
use worker::{Job, Reply, View, Worker};

#[derive(Debug, Clone)]
pub enum Action {
    Open,
    OpenProject,
    SaveProject,
    Export,
    Copy,
    Cancel,
    Reset,
    Play,
    Monitor,
    Restart,
    FullSource,
    Seek(f64),
    Mode(u8),
    Edit(&'static str, String),
    Crop([f64; 4]),
    ClearCrop,
    Drop(PathBuf),
}

pub struct App {
    pub name: String,
    pub info: String,
    pub summary: String,
    pub status: String,
    pub canvas: String,
    pub format: String,
    pub zoom: String,
    pub fps: String,
    pub start: String,
    pub seconds: String,
    pub settings: Settings,
    pub mode: u8,
    pub acceleration: Acceleration,
    pub loaded: bool,
    pub opening: bool,
    pub animated: bool,
    pub video: bool,
    pub has_audio: bool,
    pub playing: bool,
    pub monitor: bool,
    audio: Option<ashenmere_ascii::media::Monitor>,
    pub busy: bool,
    pub valid: bool,
    pub can_copy: bool,
    pub position: f64,
    pub duration: f64,
    pub progress: f32,
    pub preview: RgbaImage,
    pub revision: u64,
    pub crop_image: RgbaImage,
    pub formats: Vec<String>,
    source: Option<Arc<Info>>,
    plan: Option<Arc<Plan>>,
    timing: Timing,
    text: String,
    index: usize,
    drawing: bool,
    play_start: (Instant, f64),
    worker: Worker,
}

fn display_time(time: ashenmere_ascii::timing::Time) -> String {
    format!("{:.9}", number(time))
        .trim_end_matches('0')
        .trim_end_matches('.')
        .into()
}

impl App {
    pub fn new(path: Option<&Path>, notify: impl Fn() + Send + 'static) -> Self {
        let mut app = Self {
            name: String::new(),
            info: String::new(),
            summary: String::new(),
            status: "Ready".into(),
            canvas: "Auto (sharp)".into(),
            format: "PNG".into(),
            zoom: "Fit".into(),
            fps: "24".into(),
            start: "0".into(),
            seconds: "5".into(),
            settings: Settings::default(),
            mode: 1,
            acceleration: Acceleration::from_env(),
            loaded: false,
            opening: false,
            animated: false,
            video: false,
            has_audio: false,
            playing: false,
            monitor: false,
            audio: None,
            busy: false,
            valid: false,
            can_copy: false,
            position: 0.,
            duration: 0.,
            progress: 0.,
            preview: RgbaImage::default(),
            revision: 0,
            crop_image: RgbaImage::default(),
            formats: vec!["PNG".into(), "TXT".into()],
            source: None,
            plan: None,
            timing: Timing::fields("24", "0", "5").unwrap(),
            text: String::new(),
            index: 0,
            drawing: false,
            play_start: (Instant::now(), 0.),
            worker: Worker::start(notify),
        };
        if let Some(path) = path {
            app.open(path.into())
        }
        app
    }

    fn open(&mut self, path: PathBuf) {
        self.playing = false;
        self.opening = true;
        self.progress = 0.;
        self.status = "Opening media…".into();
        self.worker.submit(Job::Open(path));
    }

    fn opened(&mut self, source: Arc<Info>) {
        self.opening = false;
        self.loaded = true;
        self.name = source
            .input
            .path
            .file_name()
            .unwrap_or_default()
            .to_string_lossy()
            .into();
        self.info = source.description.clone();
        self.animated = source.animated;
        self.video = source.video;
        self.has_audio = source.has_audio;
        self.monitor = false;
        self.formats = source.formats().iter().map(|s| s.to_string()).collect();
        self.format = source.input.format.clone();
        if source.input.project || self.source.is_none() {
            self.canvas = source.input.canvas.clone();
            self.settings = source.input.settings.clone();
        } else {
            self.settings.crop.clear();
            if still::canvas(&mut self.settings, &self.canvas, source.size).is_err()
                || self.settings.validate().is_err()
            {
                self.canvas = source.input.canvas.clone();
                self.settings = source.input.settings.clone();
            }
        }
        self.set_timing(source.input.timing);
        self.position = 0.;
        self.duration = if self.animated {
            number(self.timing.seconds)
        } else {
            0.
        };
        if self.source.is_some() {
            self.preview = RgbaImage::default();
            self.revision += 1;
        }
        self.summary.clear();
        self.crop_image = RgbaImage::default();
        self.plan = None;
        self.source = Some(source);
        self.draw();
    }

    fn set_timing(&mut self, t: Timing) {
        self.timing = t;
        t.apply(&mut self.settings);
        self.fps = t.fps.map(display_time).unwrap_or_else(|| "Source".into());
        self.start = display_time(t.start);
        self.seconds = display_time(t.seconds);
    }

    fn view(&self) -> Box<View> {
        Box::new(View {
            settings: self.settings.clone(),
            timing: self.timing,
            format: self.format.to_ascii_lowercase(),
            mode: self.mode,
            fit: self.zoom == "Fit",
            position: self.position,
            acceleration: self.acceleration,
            crop_index: (!self.crop_image.is_empty()).then_some(self.index),
        })
    }

    fn draw(&mut self) {
        if !self.playing {
            self.valid = false;
            self.can_copy = false;
            self.status = "Rendering…".into();
        }
        self.drawing = true;
        self.worker.submit(Job::Draw(self.view()));
    }

    pub fn active(&self) -> bool {
        self.playing || self.drawing || self.busy || self.opening
    }

    fn listen(&mut self) {
        self.audio = None;
        if self.playing
            && self.monitor
            && self.has_audio
            && self.settings.r#loop == "Repeat"
            && self.position < self.duration
            && let Some(src) = &self.source
        {
            match ashenmere_ascii::media::Monitor::play(
                &src.input.path,
                src.audio_position(self.timing, self.position),
                self.duration - self.position,
            ) {
                Ok(audio) => self.audio = Some(audio),
                Err(message) => {
                    self.monitor = false;
                    self.status = message;
                }
            }
        }
    }

    pub fn tick(&mut self) -> bool {
        let mut changed = false;
        while let Some(reply) = self.worker.receive() {
            changed = true;
            match reply {
                Reply::First(pixels) => {
                    if self.source.is_none() {
                        self.loaded = true;
                        self.preview = pixels;
                        self.revision += 1;
                    }
                    self.status = "Indexing video…".into();
                }
                Reply::Opened(source, fallback) => {
                    self.opened(source);
                    if let Some(raw) = fallback {
                        self.crop_image = raw.clone();
                        self.preview = raw;
                        self.revision += 1;
                    }
                }
                Reply::Frame(frame) => {
                    self.drawing = false;
                    self.valid = true;
                    self.can_copy = true;
                    self.text = frame.text;
                    self.index = frame.index;
                    self.preview = frame.pixels;
                    if let Some(crop) = frame.crop {
                        self.crop_image = crop;
                    }
                    self.revision += 1;
                    self.plan = frame.plan;
                    let s = &self.settings;
                    self.summary = format!("{} × {} px · {} columns", s.width, s.height, s.columns);
                    if let Some(plan) = &self.plan {
                        self.duration = number(plan.duration());
                        self.position = self.position.min(self.duration);
                        self.summary +=
                            &format!(" · {} frames · {:.3} s", plan.frames.len(), self.duration);
                    }
                    self.status = format!(
                        "{} · {}",
                        if self.playing { "Playing" } else { "Ready" },
                        frame.backend
                    );
                }
                Reply::Progress(f) => self.progress = f,
                Reply::Saved(status) => {
                    self.busy = false;
                    self.progress = 1.;
                    self.status = status;
                }
                Reply::Failed(error) => {
                    if self.opening {
                        self.loaded = self.source.is_some();
                        self.opening = false;
                        if self.loaded && self.drawing {
                            self.draw()
                        }
                    } else if self.busy {
                        self.busy = false;
                        self.progress = 0.;
                    } else {
                        self.drawing = false;
                        self.valid = false;
                        self.can_copy = false;
                        self.playing = false;
                    }
                    self.status = error;
                    break;
                }
            }
        }
        if self.playing && !self.drawing && self.duration > 0. {
            let elapsed = self.play_start.1 + self.play_start.0.elapsed().as_secs_f64();
            self.position = elapsed % self.duration;
            if elapsed >= self.duration {
                self.play_start = (Instant::now(), self.position);
                self.listen();
            }
            if worker::frame_at(self.plan.as_deref(), self.position) != self.index {
                self.draw()
            }
            changed = true;
        }
        if !self.playing {
            self.audio = None;
        }
        if let Some(message) = self.audio.as_ref().and_then(|a| a.error()) {
            self.audio = None;
            self.monitor = false;
            self.status = message;
            self.playing = false;
            changed = true;
        }
        changed
    }

    pub fn update(&mut self, action: Action) {
        if !matches!(action, Action::Monitor) {
            self.audio = None;
        }
        if let Err(e) = self.apply(action) {
            self.status = e;
        }
    }

    fn apply(&mut self, action: Action) -> Result<(), String> {
        if self.busy || self.opening {
            if matches!(action, Action::Cancel) {
                self.worker.cancel();
                self.status = "Cancelling…".into();
            }
            return Ok(());
        }
        match action {
            Action::Open | Action::OpenProject => {
                self.playing = false;
                if let Some(path) = platform::choose(
                    matches!(action, Action::OpenProject).then_some("json"),
                    false,
                )? {
                    self.open(path)
                }
                return Ok(());
            }
            Action::Drop(path) => {
                self.open(path);
                return Ok(());
            }
            _ => {}
        }
        let Some(source) = self.source.clone() else {
            return Ok(());
        };
        let was_playing = self.playing;
        self.playing = false;
        let mut settings = self.settings.clone();
        let mut canvas = self.canvas.clone();
        let mut timing = self.timing;
        match action {
            Action::Cancel | Action::Open | Action::OpenProject | Action::Drop(_) => return Ok(()),
            Action::SaveProject | Action::Export => {
                let project = matches!(action, Action::SaveProject);
                if !self.valid || (project && self.drawing) {
                    return Err("Wait for a valid preview.".into());
                }
                let extension = if project {
                    "json".into()
                } else {
                    self.format.to_ascii_lowercase()
                };
                if let Some(path) = platform::choose(Some(&extension), true)? {
                    self.start_save(project, path);
                }
                return Ok(());
            }
            Action::Copy => {
                if self.can_copy {
                    platform::copy(&self.text)?;
                    self.status = "ASCII copied".into();
                }
                return Ok(());
            }
            Action::Reset => {
                settings = Settings::default();
                timing = source.full;
                canvas = "Auto (sharp)".into();
                self.position = 0.;
                self.mode = 1;
                self.zoom = "Fit".into();
            }
            Action::Mode(mode) => self.mode = mode.min(2),
            Action::FullSource => {
                timing = source.full;
                settings.r#loop = "Repeat".into();
                self.position = 0.;
            }
            Action::Restart => self.position = 0.,
            Action::Monitor => {
                self.playing = was_playing;
                self.monitor = !self.monitor && self.has_audio && self.settings.r#loop == "Repeat";
                self.listen();
                return Ok(());
            }
            Action::Play => {
                self.playing = !was_playing && self.animated && self.valid;
                self.status = if self.playing { "Playing" } else { "Paused" }.into();
                self.play_start = (Instant::now(), self.position);
                self.listen();
                return Ok(());
            }
            Action::Seek(t) => self.position = t.clamp(0., self.duration),
            Action::Crop(bounds) => settings.crop = bounds.map(|v| format!("{v:.8}")).join(","),
            Action::ClearCrop => settings.crop.clear(),
            Action::Edit(key, value) => {
                let text = value.trim();
                match key {
                    "renderer" | "encoder" => {
                        let device = match text {
                            "0" => Device::Auto,
                            "1" => Device::Cpu,
                            "2" => Device::Gpu,
                            _ => return Err("Unknown device.".into()),
                        };
                        if key == "encoder" {
                            self.acceleration.encoder = device;
                            self.status = "Encoder set for the next MP4 export.".into();
                            return Ok(());
                        }
                        self.acceleration.renderer = device;
                    }
                    "zoom" if ["Fit", "100%", "200%"].contains(&text) => self.zoom = value,
                    "format" if self.formats.contains(&value) => self.format = value,
                    "canvas" => canvas = value,
                    "start" => timing.start = parse_time(text)?,
                    "seconds" => timing.seconds = parse_time(text)?,
                    "fps" => {
                        timing.fps = if text.eq_ignore_ascii_case("source") {
                            None
                        } else {
                            Some(parse_time(text)?)
                        }
                    }
                    _ => {
                        if key == "width" || key == "height" {
                            canvas = "Custom".into()
                        }
                        if key == "ramp" {
                            settings.custom.clear();
                        }
                        edit_setting(&mut settings, key, value)?;
                    }
                }
            }
        }
        timing.apply(&mut settings);
        still::canvas(&mut settings, &canvas, source.size)?;
        settings.validate()?;
        if timing != self.timing || settings.r#loop != self.settings.r#loop {
            self.position = 0.;
        }
        if settings.r#loop == "Ping-pong" {
            self.monitor = false;
        }
        self.settings = settings;
        self.canvas = canvas;
        self.set_timing(timing);
        self.draw();
        Ok(())
    }

    fn start_save(&mut self, project: bool, path: PathBuf) {
        self.busy = true;
        self.progress = 0.;
        let job = if project {
            self.status = "Saving project…".into();
            Job::Save(self.view(), path, self.canvas.clone())
        } else {
            self.status = "Exporting…".into();
            Job::Export(self.view(), path, self.index)
        };
        self.drawing = false;
        self.worker.submit(job);
    }

    pub fn shutdown(&mut self) {
        self.audio = None;
        self.worker.stop();
        ashenmere_ascii::media::Monitor::shutdown();
    }
}

fn edit_setting(s: &mut Settings, key: &str, value: String) -> Result<(), String> {
    use serde_json::Value;
    let mut fields = serde_json::to_value(&*s).map_err(|e| e.to_string())?;
    let field = fields.get_mut(key).ok_or("Unknown control value.")?;
    *field = match field {
        Value::String(_) => value.into(),
        Value::Bool(_) => value
            .parse::<bool>()
            .map_err(|_| "Expected a switch.")?
            .into(),
        Value::Number(n) if n.is_u64() => value
            .trim()
            .parse::<u32>()
            .map_err(|_| "Enter a whole number.")?
            .into(),
        Value::Number(_) => value
            .trim()
            .parse::<f64>()
            .map_err(|_| "Enter a number.")?
            .into(),
        _ => return Err("Unsupported setting.".into()),
    };
    *s = serde_json::from_value(fields).map_err(|_| format!("Invalid {key} value."))?;
    Ok(())
}
