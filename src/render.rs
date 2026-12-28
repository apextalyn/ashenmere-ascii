// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

//! Natural renderer. A renderer owns its atlas and calibration across frames.
mod atlas;
mod gpu;
mod landscape;
use crate::profile;
pub use gpu::Graphics;
pub use landscape::Landscape;
use std::sync::OnceLock;
mod resample;
mod tone;

#[cfg(test)]
mod tests;

use image::{DynamicImage, RgbImage, RgbaImage};
use serde::{Deserialize, Serialize};
use std::path::Path;
use std::{sync::LazyLock, thread};
use tone::{Calibration, Cell, Palette};

// SPDX-SnippetBegin
// SPDX-SnippetCopyrightText: 2025 cascii contributors
// SPDX-License-Identifier: MIT
const DETAILED: &str = " .'`^,:;Il!i><~+_-?][}{1)(|/tfjrxnuvczXYUJCLQ0OZmwqpdbkhao*#MW&8%B@$";
// SPDX-SnippetEnd

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Settings {
    pub width: u32,
    pub height: u32,
    pub columns: u32,
    pub font_ratio: f64,
    pub luminance: u8,
    pub ramp: String,
    pub custom: String,
    pub color: String,
    pub background: String,
    pub brightness: f32,
    pub contrast: f32,
    pub gamma: f32,
    pub saturation: f32,
    pub sharpen: f32,
    pub invert: bool,
    pub transparent: bool,
    pub fit: String,
    pub crop: String,
    pub font: String,
    pub color_lift: f32,
    pub gradient_low: String,
    pub gradient_high: String,
    pub fps: Option<f64>,
    pub seconds: f64,
    pub start: f64,
    pub r#loop: String,
    pub keep_audio: bool,
    pub hardware_encode: bool,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            width: 1440,
            height: 720,
            columns: 200,
            font_ratio: 0.7,
            luminance: 1,
            ramp: "Detailed".into(),
            custom: String::new(),
            color: "Original".into(),
            background: "#000000".into(),
            brightness: 0.,
            contrast: 1.,
            gamma: 1.,
            saturation: 1.,
            sharpen: 0.,
            invert: false,
            transparent: false,
            fit: "Contain".into(),
            crop: String::new(),
            font: String::new(),
            color_lift: 0.12,
            gradient_low: "#2544b8".into(),
            gradient_high: "#b9f6ff".into(),
            fps: Some(24.),
            seconds: 5.,
            start: 0.,
            r#loop: "Repeat".into(),
            keep_audio: true,
            hardware_encode: false,
        }
    }
}

fn color(text: &str) -> Result<[u8; 3], String> {
    let hex = text
        .strip_prefix('#')
        .filter(|s| s.len() == 6 && s.bytes().all(|b| b.is_ascii_hexdigit()))
        .ok_or("Expected a color in #RRGGBB format.")?;
    let value = u32::from_str_radix(hex, 16).map_err(|e| e.to_string())?;
    let [_, r, g, b] = value.to_be_bytes();
    Ok([r, g, b])
}

impl Settings {
    fn characters(&self) -> Result<&str, String> {
        let ramp = match self.ramp.as_str() {
            "Detailed" => DETAILED,
            "Classic" => " .:-=+*#%@",
            "Binary" => " 01",
            "Blocks" => " ░▒▓█",
            "Minimal" => " .+o#@",
            "Fine lines" => " .`:,;-_=+|/\\()[]<>x*#%@",
            "Dots" => " .:oO@",
            "Dense" => " .,:;irsXA253hMHGS#9B&@",
            _ => return Err("Unknown character set.".into()),
        };
        if let Some(first) = self.custom.chars().next() {
            if self.custom.chars().count() > 128
                || self.custom.chars().all(|c| c == first)
                || self
                    .custom
                    .chars()
                    .any(|c| c.is_control() || (c != ' ' && c.is_whitespace()))
            {
                return Err(
                    "Use 2–128 printable characters, including at least two distinct symbols."
                        .into(),
                );
            }
            return Ok(&self.custom);
        }
        Ok(ramp)
    }

    pub(crate) fn crop_bounds(&self) -> Result<[f64; 4], String> {
        if self.crop.is_empty() {
            return Ok([0., 0., 1., 1.]);
        }
        let mut fields = self.crop.split(',');
        let mut rect = [0.; 4];
        for v in &mut rect {
            *v = fields
                .next()
                .and_then(|s| s.trim().parse().ok())
                .ok_or("Invalid crop.")?;
        }
        let [l, t, r, b] = rect;
        if fields.next().is_some() || !(0. <= l && l < r && r <= 1. && 0. <= t && t < b && b <= 1.)
        {
            return Err("Invalid crop.".into());
        }
        Ok(rect)
    }

    pub fn validate(&self) -> Result<(), String> {
        if !(1..=4096).contains(&self.width)
            || !(1..=4096).contains(&self.height)
            || self.width * self.height > MAX_PIXELS
            || !(20..=400).contains(&self.columns)
            || !(0.35..=1.).contains(&self.font_ratio)
        {
            return Err(
                "Use a canvas up to 4096 px, 20–400 columns and a 0.35–1 font ratio.".into(),
            );
        }
        if !grid_fits(self.width, self.height, self.columns, self.font_ratio) {
            let limit = (20..self.columns)
                .rev()
                .find(|&n| grid_fits(self.width, self.height, n, self.font_ratio));
            return Err(match limit {
                Some(n) => format!("Grid too large. Try {n} columns or crop to a wider aspect."),
                None => "Grid too large. Lower the font ratio or crop to a wider aspect.".into(),
            });
        }
        if self.fps.is_some_and(|fps| !(1.0..=120.).contains(&fps))
            || !(0.01..=3600.).contains(&self.seconds)
            || !self.start.is_finite()
            || self.start < 0.
            || !matches!(self.r#loop.as_str(), "Repeat" | "Ping-pong")
            || !matches!(self.fit.as_str(), "Contain" | "Cover")
        {
            return Err("Invalid timing, loop or fit mode.".into());
        }
        if !(-1.0..=1.).contains(&self.brightness)
            || !(0.1..=3.).contains(&self.contrast)
            || !(0.1..=4.).contains(&self.gamma)
            || !(0.0..=3.).contains(&self.saturation)
            || !(0.0..=2.).contains(&self.sharpen)
            || !(0.0..=1.).contains(&self.color_lift)
        {
            return Err("Invalid tone setting.".into());
        }
        self.characters()?;
        self.crop_bounds()?;
        color(&self.background)?;
        Palette::new(self)?;
        Ok(())
    }
}

const MAX_PIXELS: u32 = 8_847_360;

fn geometry(w: u32, h: u32, cols: u32, ratio: f64) -> (u32, u32, u32) {
    let rows = ((cols as f64 * ratio * h as f64 / w as f64).round_ties_even() as u32).max(1);
    (rows, w.div_ceil(cols).max(8), h.div_ceil(rows).max(8))
}

fn grid_fits(w: u32, h: u32, cols: u32, ratio: f64) -> bool {
    let (rows, cw, ch) = geometry(w, h, cols, ratio);
    let cells = cols as u64 * rows as u64;
    cells <= 250_000 && cells * cw as u64 * ch as u64 <= 12_000_000
}

pub fn sharp_size(w: u32, h: u32, columns: u32, font_ratio: f64) -> (u32, u32) {
    if w == 0 || h == 0 || !(20..=400).contains(&columns) || !(0.35..=1.).contains(&font_ratio) {
        return (0, 0);
    }
    let (w, h) = (w as f64, h as f64);
    let scale = (columns as f64 * 10. / w)
        .max(1.)
        .min(4096. / w.max(h))
        .min((MAX_PIXELS as f64 / (w * h)).sqrt());
    let width = ((w * scale).round_ties_even() as u32).max(1);
    let height = ((h * scale).round_ties_even() as u32).clamp(1, MAX_PIXELS / width);
    if grid_fits(width, height, columns, font_ratio) {
        return (width, height);
    }
    // A one-pixel change can remove a whole row at the raster memory limit.
    let error = |x: u32, y: u32| (x as f64 * h / (y as f64 * w) - 1.).abs();
    let tolerance = 0.0025_f64.max(error(width, height));
    for edge in (1..width.max(height)).rev() {
        let other = ((edge as f64 * w.min(h) / w.max(h)).round_ties_even() as u32).max(1);
        let (x, y) = if w >= h { (edge, other) } else { (other, edge) };
        if x * y <= MAX_PIXELS && error(x, y) <= tolerance && grid_fits(x, y, columns, font_ratio) {
            return (x, y);
        }
    }
    (width, height)
}

// Reserve the FFmpeg input padding without exposing it through the public pixel slice.
fn raster_buffer(len: usize) -> Vec<u8> {
    let mut buffer = vec![0; len + 64];
    buffer.truncate(len);
    buffer
}

pub struct Rendered {
    pub image: DynamicImage,
    pub text: String,
    pub cols: u32,
    pub rows: u32,
    pub backend: &'static str,
}

pub struct Renderer {
    s: Settings,
    ramp: Vec<char>,
    rows: u32,
    cw: usize,
    ch: usize,
    masks: Vec<u8>,
    palette: Palette,
    calibration: Option<Calibration>,
    crop: [f64; 4],
    resize: [OnceLock<resample::Resize>; 2],
}

// Limit concurrent row bands so video encoding and the UI have room to run.
fn bands<T: Send>(out: &mut [T], stride: usize, paint: impl Fn(usize, &mut [T]) + Sync) {
    static WORKERS: LazyLock<usize> =
        LazyLock::new(|| thread::available_parallelism().map_or(1, |n| n.get().min(4)));
    if std::mem::size_of_val(out) < 128 * 1024 || *WORKERS == 1 {
        return paint(0, out);
    }
    let rows = (out.len() / stride).div_ceil(*WORKERS);
    let paint = &paint;
    thread::scope(|scope| {
        let mut blocks = out.chunks_mut(rows * stride);
        let first = blocks.next().unwrap();
        for (i, block) in blocks.enumerate() {
            scope.spawn(move || paint((i + 1) * rows, block));
        }
        paint(0, first);
    });
}

impl Renderer {
    pub fn new(s: &Settings, font: &Path) -> Result<Self, String> {
        let _init = profile::span("calibration_us");
        s.validate()?;
        let (rows, cw, ch) = geometry(s.width, s.height, s.columns, s.font_ratio);
        let ramp: Vec<_> = s.characters()?.chars().collect();
        let masks = atlas::build(
            font,
            &ramp,
            cw as usize,
            ch as usize,
            s.custom.is_empty() && s.ramp == "Detailed",
        )?;
        let bg = color(&s.background)?;
        let calibration = (!s.transparent).then(|| Calibration::new(s, &ramp, &masks, bg));
        Ok(Self {
            s: s.clone(),
            ramp,
            rows,
            cw: cw as usize,
            ch: ch as usize,
            masks,
            calibration,
            palette: Palette::new(s)?,
            crop: s.crop_bounds()?,
            resize: Default::default(),
        })
    }

    /// Reuse masks and measured response curves for edits that leave glyphs unchanged.
    pub fn update(&mut self, s: &Settings, font: &Path) -> Result<(), String> {
        if self.s == *s {
            return Ok(());
        }
        s.validate()?;
        let (rows, cw, ch) = geometry(s.width, s.height, s.columns, s.font_ratio);
        if self.s.ramp != s.ramp
            || self.s.custom != s.custom
            || self.s.font != s.font
            || self.cw != cw as usize
            || self.ch != ch as usize
        {
            *self = Self::new(s, font)?;
            return Ok(());
        }
        let palette = Palette::new(s)?;
        if self.s.transparent != s.transparent
            || self.s.background != s.background
            || self.s.gamma != s.gamma
            || self.s.luminance != s.luminance
        {
            let bg = color(&s.background)?;
            self.calibration =
                (!s.transparent).then(|| Calibration::new(s, &self.ramp, &self.masks, bg));
        }
        if (self.rows, self.s.columns, self.s.width, self.s.height)
            != (rows, s.columns, s.width, s.height)
        {
            self.resize = Default::default();
        }
        self.rows = rows;
        self.palette = palette;
        self.crop = s.crop_bounds()?;
        self.s = s.clone();
        Ok(())
    }

    fn cells(&self, input: &RgbImage) -> Result<Vec<Cell>, String> {
        let pixels = {
            let _sample = profile::span("sampling_us");
            resample::sample(input, &self.s, self.crop, self.rows)?
        };
        let _tone = profile::span("tone_us");
        Ok(pixels
            .into_iter()
            .map(|pixel| {
                tone::cell(
                    pixel,
                    &self.s,
                    &self.ramp,
                    &self.palette,
                    self.calibration.as_ref(),
                )
            })
            .collect())
    }

    fn lines(&self, cells: &[Cell]) -> String {
        let mut text = String::with_capacity(cells.len() + self.rows as usize);
        for (row, line) in cells.chunks_exact(self.s.columns as usize).enumerate() {
            if row != 0 {
                text.push('\n');
            }
            for c in line {
                text.push(if c.active { self.ramp[c.id] } else { ' ' });
            }
        }
        text
    }

    pub fn text(&self, input: &RgbImage) -> Result<String, String> {
        self.cells(input).map(|cells| self.lines(&cells))
    }

    pub fn render(&self, input: &RgbImage) -> Result<Rendered, String> {
        self.compose(input, false, true, None)
    }

    pub fn dimensions(&self, fit: bool) -> (u32, u32) {
        if !fit {
            return (self.s.width, self.s.height);
        }
        let (w, h) = (self.s.width as f64, self.s.height as f64);
        let scale = (1200. / w).min(800. / h).min(1.);
        (
            ((w * scale).round() as u32).max(1),
            ((h * scale).round() as u32).max(1),
        )
    }

    /// Keep a single source of truth for cells, masks and integer resize coefficients.
    pub fn compose(
        &self,
        input: &RgbImage,
        fit: bool,
        with_text: bool,
        graphics: Option<&mut Graphics>,
    ) -> Result<Rendered, String> {
        let cells = self.cells(input)?;
        let text = if with_text {
            self.lines(&cells)
        } else {
            String::new()
        };
        let (dw, dh) = self.dimensions(fit);
        let software = || self.software(&cells, dw, dh, fit);
        let (image, backend) = if let Some(gpu) = graphics
            && let Some(image) = gpu.paint(self, &cells, dw, dh)
        {
            if gpu.verified {
                (image, "Direct3D 11")
            } else {
                let reference = software();
                if image.as_bytes() == reference.as_bytes() {
                    gpu.verified = true;
                    (image, "Direct3D 11")
                } else {
                    gpu.reject("GPU self-check failed".into());
                    (reference, "CPU")
                }
            }
        } else {
            (software(), "CPU")
        };
        profile::note("renderer", backend);
        Ok(Rendered {
            image,
            backend,
            text,
            cols: self.s.columns,
            rows: self.rows,
        })
    }

    fn software(&self, cells: &[Cell], dw: u32, dh: u32, fit: bool) -> DynamicImage {
        let paint = profile::span("cpu_paint_us");
        let cols = self.s.columns;
        let width = cols as usize * self.cw;
        let height = self.rows as usize * self.ch;
        let channels = if self.s.transparent { 4 } else { 3 };
        let mut pixels = raster_buffer(width * height * channels);
        let stride = width * channels;
        bands(&mut pixels, stride * self.ch, |first, block| {
            let lines = cells[first * cols as usize..].chunks_exact(cols as usize);
            for (dest, line) in block.chunks_exact_mut(stride * self.ch).zip(lines) {
                for (y, scanline) in dest.chunks_exact_mut(stride).enumerate() {
                    for (tile, cell) in scanline.chunks_exact_mut(self.cw * channels).zip(line) {
                        let start = (cell.id * self.ch + y) * self.cw;
                        let mask = &self.masks[start..start + self.cw];
                        if let Some(plan) = &self.calibration {
                            plan.paint(tile, cell, mask);
                        } else {
                            for (pixel, &alpha) in tile.as_chunks_mut::<4>().0.iter_mut().zip(mask)
                            {
                                pixel[..3].copy_from_slice(&cell.ink);
                                pixel[3] = if cell.active { alpha } else { 0 };
                            }
                        }
                    }
                }
            }
        });
        drop(paint);
        let _resize = profile::span("cpu_resize_us");
        let resize = self.resize[usize::from(fit)]
            .get_or_init(|| resample::Resize::new((width, height), (dw as usize, dh as usize)));
        if self.s.transparent {
            DynamicImage::ImageRgba8(RgbaImage::from_raw(dw, dh, resize.rgba(pixels)).unwrap())
        } else {
            DynamicImage::ImageRgb8(RgbImage::from_raw(dw, dh, resize.apply::<3>(pixels)).unwrap())
        }
    }
}

pub fn render(input: &RgbImage, settings: &Settings, font: &Path) -> Result<Rendered, String> {
    Renderer::new(settings, font)?.render(input)
}
