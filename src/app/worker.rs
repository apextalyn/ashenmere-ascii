// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

//! The window never owns a decoder. Keep the latest request and discard late replies.
use ashenmere_ascii::{
    platform,
    project::{Timing, number},
    render::{Renderer, Settings},
    source::{Acceleration, Info, Source},
    timing::Plan,
};
use image::{RgbImage, RgbaImage, imageops};
use std::{
    path::PathBuf,
    sync::{
        Arc,
        atomic::{AtomicBool, AtomicU64, Ordering},
        mpsc,
    },
    thread,
};

pub struct View {
    pub settings: Settings,
    pub timing: Timing,
    pub format: String,
    pub mode: u8,
    pub fit: bool,
    pub position: f64,
    pub acceleration: Acceleration,
    pub crop_index: Option<usize>,
}

pub enum Job {
    Open(PathBuf),
    Draw(Box<View>),
    Export(Box<View>, PathBuf, usize),
    Save(Box<View>, PathBuf, String),
    Stop,
}
pub struct Preview {
    pub pixels: RgbaImage,
    pub crop: Option<RgbaImage>,
    pub backend: String,
    pub text: String,
    pub index: usize,
    pub plan: Option<Arc<Plan>>,
}
pub enum Reply {
    First(RgbaImage),
    Opened(Arc<Info>, Option<RgbaImage>),
    Frame(Preview),
    Progress(f32),
    Saved(String),
    Failed(String),
}

pub struct Worker {
    jobs: mpsc::Sender<(u64, Job)>,
    results: mpsc::Receiver<(u64, Reply)>,
    latest: Arc<AtomicU64>,
    cancel: Arc<AtomicBool>,
    aborted: Arc<AtomicU64>,
    handle: Option<thread::JoinHandle<()>>,
}

impl Worker {
    pub fn start(notify: impl Fn() + Send + 'static) -> Self {
        let (jobs, recv) = mpsc::channel();
        let (send, results) = mpsc::channel();
        let latest = Arc::new(AtomicU64::new(0));
        let cancel = Arc::new(AtomicBool::new(false));
        let aborted = Arc::new(AtomicU64::new(0));
        let mut worker = Self {
            aborted: aborted.clone(),
            jobs,
            results,
            latest: latest.clone(),
            cancel: cancel.clone(),
            handle: None,
        };
        worker.handle = Some(thread::spawn(move || {
            let mut session: Option<Session> = None;
            while let Ok((id, job)) = recv.recv() {
                if matches!(job, Job::Stop) {
                    break;
                }
                cancel.store(false, Ordering::Release);
                if id != latest.load(Ordering::Acquire) {
                    continue;
                }
                let emit = |reply| {
                    let wake = !matches!(reply, Reply::Progress(_));
                    if send.send((id, reply)).is_ok()
                        && wake
                        && id == latest.load(Ordering::Acquire)
                    {
                        notify();
                    }
                };
                let run = || -> Result<Reply, String> {
                    if aborted.load(Ordering::Acquire) >= id {
                        return Err("Cancelled".into());
                    }
                    if let Job::Open(path) = job {
                        let mut source = Source::open(
                            &path,
                            cancel.clone(),
                            Some(&|img| emit(Reply::First(thumbnail(img)))),
                        )?;
                        let info = source.info.clone();
                        let fallback = if !info.animated && info.input.settings.validate().is_err()
                        {
                            Some(thumbnail(source.frame(0)?))
                        } else {
                            None
                        };
                        let mut next = Session {
                            source,
                            renderer: None,
                            font: platform::font()?,
                            plan: None,
                        };
                        if info.input.project && info.animated {
                            next.prepare(
                                info.input.timing,
                                info.input.settings.r#loop == "Ping-pong",
                                info.input.format.to_ascii_lowercase(),
                            )?;
                        }
                        if cancel.load(Ordering::Acquire) {
                            return Err("Cancelled".into());
                        }
                        session = Some(next);
                        return Ok(Reply::Opened(info, fallback));
                    }
                    let active = session.as_mut().ok_or("Open media first.")?;
                    match job {
                        Job::Draw(view) => active.draw(*view).map(Reply::Frame),
                        Job::Export(view, path, index) => {
                            let mut last = 0;
                            active.source.acceleration = view.acceleration;
                            active.source.export(
                                &path,
                                &view.settings,
                                view.timing,
                                &view.format,
                                Some(index),
                                |done, total| {
                                    let step = done * 1000 / total;
                                    if step != last {
                                        emit(Reply::Progress(step as f32 / 1000.));
                                        last = step;
                                    }
                                },
                            )?;
                            Ok(Reply::Saved(format!(
                                "Export complete · {}",
                                active.source.last_backend
                            )))
                        }
                        Job::Save(view, path, canvas) => {
                            let info = &active.source.info;
                            info.input.save(
                                &path,
                                &view.settings,
                                view.timing,
                                (&canvas, &view.format.to_uppercase()),
                                info.rate,
                                &cancel,
                            )?;
                            Ok(Reply::Saved("Project saved".into()))
                        }
                        _ => unreachable!(),
                    }
                };
                emit(run().unwrap_or_else(Reply::Failed));
            }
        }));
        worker
    }
    pub fn submit(&self, job: Job) {
        let id = self.latest.fetch_add(1, Ordering::AcqRel) + 1;
        self.cancel.store(true, Ordering::Release);
        let _ = self.jobs.send((id, job));
    }
    pub fn cancel(&self) {
        self.aborted
            .store(self.latest.load(Ordering::Acquire), Ordering::Release);
        self.cancel.store(true, Ordering::Release);
    }
    pub fn receive(&self) -> Option<Reply> {
        loop {
            match self.results.try_recv() {
                Ok((id, reply)) if id == self.latest.load(Ordering::Acquire) => return Some(reply),
                Ok(_) => continue,
                Err(mpsc::TryRecvError::Disconnected) if self.handle.is_some() => {
                    return Some(Reply::Failed(
                        "Media worker stopped. Reopen the application.".into(),
                    ));
                }
                _ => return None,
            }
        }
    }
    pub fn stop(&mut self) {
        if let Some(handle) = self.handle.take() {
            self.latest.fetch_add(1, Ordering::AcqRel);
            self.cancel();
            let _ = self.jobs.send((0, Job::Stop));
            let _ = handle.join();
        }
    }
}
impl Drop for Worker {
    fn drop(&mut self) {
        self.stop();
    }
}

fn thumbnail(input: &RgbImage) -> RgbaImage {
    let (w, h) = input.dimensions();
    let scale = (1024. / w as f64).min(680. / h as f64).min(1.);
    let (w, h) = (
        ((w as f64 * scale).round() as u32).max(1),
        ((h as f64 * scale).round() as u32).max(1),
    );
    let rgb = imageops::thumbnail(input, w, h);
    image::DynamicImage::ImageRgb8(rgb).into_rgba8()
}

type CachedPlan = (Timing, bool, String, Arc<Plan>);
struct Session {
    source: Source,
    renderer: Option<Renderer>,
    font: PathBuf,
    plan: Option<CachedPlan>,
}
impl Session {
    fn prepare(&mut self, timing: Timing, ping: bool, format: String) -> Result<(), String> {
        if self.source.info.animated
            && self
                .plan
                .as_ref()
                .is_none_or(|(t, p, fmt, _)| (*t, *p, fmt) != (timing, ping, &format))
        {
            self.plan = self
                .source
                .plan(timing, ping, &format)?
                .map(|p| (timing, ping, format, Arc::new(p)));
        }
        Ok(())
    }

    fn draw(&mut self, v: View) -> Result<Preview, String> {
        self.prepare(v.timing, v.settings.r#loop == "Ping-pong", v.format)?;
        let plan = self.plan.as_ref().map(|(_, _, _, p)| p.clone());
        let index = frame_at(plan.as_deref(), v.position);
        let renderer = if let Some(r) = &mut self.renderer {
            r.update(&v.settings, &self.font)?;
            r
        } else {
            self.renderer
                .insert(Renderer::new(&v.settings, &self.font)?)
        };
        self.source.acceleration = v.acceleration;
        let (w, h) = renderer.dimensions(v.fit);
        let (pixels, text, backend) = if v.mode == 0 {
            // Original still has a matching clipboard string, but needs no glyph raster.
            let input = self.source.frame(index)?;
            let original = ashenmere_ascii::still::original(input, &v.settings, w, h);
            (
                image::DynamicImage::ImageRgb8(original).into_rgba8(),
                renderer.text(input)?,
                "Original".into(),
            )
        } else {
            let rendered =
                self.source
                    .draw(index, renderer, v.fit, true, self.source.info.animated)?;
            let mut pixels = rendered.image.into_rgba8();
            if v.mode == 2 {
                let input = self.source.frame(index)?;
                let original = ashenmere_ascii::still::original(input, &v.settings, w, h);
                for y in 0..h {
                    for x in 0..w / 2 {
                        let [r, g, b] = original.get_pixel(x, y).0;
                        pixels.put_pixel(x, y, image::Rgba([r, g, b, 255]));
                    }
                }
            }
            (pixels, rendered.text, self.source.last_backend.clone())
        };
        let crop = if v.crop_index == Some(index) {
            None
        } else {
            Some(thumbnail(self.source.frame(index)?))
        };
        Ok(Preview {
            pixels,
            crop,
            text,
            backend,
            index,
            plan,
        })
    }
}

pub fn frame_at(plan: Option<&Plan>, position: f64) -> usize {
    let Some(plan) = plan else { return 0 };
    let slot = plan
        .frames
        .partition_point(|f| number(f.start) <= position + 1e-9);
    plan.frames[slot.saturating_sub(1)].index
}
