// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

use super::{Settings, color, resample::Sample};
use std::sync::LazyLock;

pub(super) struct Cell {
    pub id: usize,
    pub ink: [u8; 3],
    pub active: bool,
}

pub(super) enum Palette {
    Original,
    Gradient([u8; 3], [u8; 3]),
    Tint([u8; 3]),
}

impl Palette {
    pub fn new(s: &Settings) -> Result<Self, String> {
        let low = color(&s.gradient_low)?;
        let high = color(&s.gradient_high)?;
        Ok(match s.color.as_str() {
            "Original" => Self::Original,
            "Gradient" => Self::Gradient(low, high),
            "White" => Self::Tint([235, 240, 245]),
            "Cyan" => Self::Tint([89, 221, 247]),
            "Amber" => Self::Tint([255, 182, 88]),
            "Green" => Self::Tint([89, 243, 146]),
            "Pink" => Self::Tint([255, 125, 190]),
            "Ice" => Self::Tint([150, 205, 255]),
            _ => return Err("Unknown color mode.".into()),
        })
    }

    fn ink(&self, density: f32) -> Option<[u8; 3]> {
        match self {
            Self::Original => None,
            Self::Tint(ink) => Some(*ink),
            Self::Gradient(a, b) => Some(std::array::from_fn(|i| {
                (a[i] as f32 + (b[i] as f32 - a[i] as f32) * density) as u8
            })),
        }
    }
}

fn linear(c: f32) -> f32 {
    if c <= 0.04045 {
        c / 12.92
    } else {
        ((c + 0.055) / 1.055).powf(2.4)
    }
}

static SRGB: LazyLock<Vec<u8>> = LazyLock::new(|| {
    (0..65536)
        .map(|i| {
            let x = i as f32 / 65535.;
            let c = if x <= 0.0031308 {
                12.92 * x
            } else {
                1.055 * x.powf(1. / 2.4) - 0.055
            };
            (c * 255.).round_ties_even() as u8
        })
        .collect()
});

fn encode(x: f32) -> u8 {
    SRGB[(x.clamp(0., 1.) * 65535.).round_ties_even() as usize]
}

static DECODE: LazyLock<[f32; 256]> =
    LazyLock::new(|| std::array::from_fn(|i| linear(i as f32 / 255.)));

fn decode(c: u8) -> f32 {
    DECODE[c as usize]
}

fn blend_table(bg: u8) -> Vec<u8> {
    let base = decode(bg);
    let mut table = Vec::with_capacity(65536);
    for fg in 0..=255 {
        let delta = decode(fg) - base;
        table.extend((0..256).map(|alpha| encode(base + (alpha as f32 / 255.) * delta)));
    }
    table
}

fn luma([r, g, b]: [f32; 3]) -> f32 {
    // Keep the measured RGB dot-product order across half-code tone boundaries.
    b.mul_add(0.0722, g.mul_add(0.7152, r * 0.2126))
}

#[test]
fn half_code_tone_from_720p_reference() {
    let rgb = [139., 152., 31.].map(|c| (c / 255. - 0.5) + 0.5);
    assert_eq!((luma(rgb) * 255.).round_ties_even(), 141.);
}

fn rank(density: f32, count: usize) -> usize {
    (density * (count - 1) as f32 + 1e-5) as usize
}

pub(super) struct Calibration {
    background: [u8; 3],
    pub(super) blend: [Vec<u8>; 3],
    coverage: Vec<f32>,
    neighbors: Vec<Vec<usize>>,
    neutral: [(usize, u8, f32); 256],
}

impl Calibration {
    pub fn new(s: &Settings, ramp: &[char], masks: &[u8], background: [u8; 3]) -> Self {
        static BLACK: LazyLock<Vec<u8>> = LazyLock::new(|| blend_table(0));
        let black = &*BLACK;
        let pixels = masks.len() / ramp.len();
        let mut coverage = Vec::with_capacity(ramp.len());
        let mut response = Vec::with_capacity(ramp.len());
        for glyph in masks.chunks_exact(pixels) {
            let mut histogram = [0u32; 256];
            for &a in glyph {
                histogram[a as usize] += 1;
            }
            let sum: u64 = glyph.iter().map(|&a| a as u64).sum();
            coverage.push((sum as f64 / pixels as f64) as f32 / 255.);
            // Measure actual quantized luminance without rasterizing 256 copies of a glyph.
            let mut curve = [0.; 256];
            for (a, n) in histogram.into_iter().enumerate().filter(|&(_, n)| n > 0) {
                for (value, lut) in curve.iter_mut().zip(black.as_chunks::<256>().0) {
                    *value += n as f32 * decode(lut[a]);
                }
            }
            response.push(curve.map(|v| v / pixels as f32));
        }
        let visible = |i: usize| ramp[i] != ' ' && coverage[i] > 0.;
        let mut neighbors = Vec::with_capacity(ramp.len());
        for i in 0..ramp.len() {
            let mut choices: Vec<_> = (i.saturating_sub(4)..(i + 5).min(ramp.len()))
                .filter(|&j| visible(j))
                .collect();
            choices.sort_by_key(|&j| j.abs_diff(i));
            if choices.is_empty() {
                choices.push(i)
            }
            neighbors.push(choices);
        }
        let scale = (0..ramp.len())
            .rfind(|&i| visible(i))
            .map_or(0., |i| coverage[i]);
        let max = coverage.iter().copied().fold(0., f32::max);
        let boost = (0.14 * scale).min((0.98 * max - scale).max(0.));
        let mut neutral = [(0, 0, scale); 256];
        let mut upper = 1.;
        for code in (0..256).rev() {
            let base = rank((code as f32 / 255.).powf(s.gamma), ramp.len());
            if code < s.luminance as usize || ramp[base] == ' ' {
                upper = 1.;
                continue;
            }
            let grey = decode(code as u8);
            let k = ((grey - 0.30) / 0.70).clamp(0., 1.);
            let goal = (grey * (scale + boost * k * k * (3. - 2. * k))).min(upper);
            let cap = encode(grey * 4.) as usize;
            let mut best = -1.;
            for &candidate in &neighbors[base] {
                let curve = &response[candidate];
                let idx = curve
                    .partition_point(|&v| v <= goal)
                    .saturating_sub(1)
                    .min(cap);
                if curve[idx] > best + 0.00020 {
                    best = curve[idx];
                    neutral[code] = (candidate, idx as u8, best / grey.max(1e-8));
                }
                if goal - best <= 0.001 {
                    break;
                }
            }
            upper = best;
        }
        let blend = background.map(|v| {
            if v == 0 {
                black.clone()
            } else {
                blend_table(v)
            }
        });
        Self {
            background,
            blend,
            coverage,
            neighbors,
            neutral,
        }
    }

    fn calibrate(
        &self,
        cell: &mut Cell,
        original: [f32; 3],
        luma_value: f32,
        density: f32,
        tint: Option<[u8; 3]>,
    ) {
        let tone = (luma_value * 255.).round_ties_even() as u8;
        let (neutral, ink, mut scale) = self.neutral[tone as usize];
        let fg = if let Some(tint) = tint {
            scale *= density;
            tint.map(decode)
        } else {
            original.map(linear)
        };
        if cell.active
            && self.background == [0; 3]
            && tint.is_none()
            && original[0] == original[1]
            && original[1] == original[2]
            && (fg[0] - decode(tone)).abs() <= 1. / 65535.
        {
            cell.id = neutral;
            cell.ink = [ink; 3];
            return;
        }
        let bg = self.background.map(decode);
        let delta: [f32; 3] = std::array::from_fn(|i| fg[i] - bg[i]);
        let mut bound = 4.0_f32;
        for i in 0..3 {
            if delta[i] > 1e-8 {
                bound = bound.min((1. - bg[i]) / delta[i]);
            }
            if delta[i] < -1e-8 {
                bound = bound.min(-bg[i] / delta[i]);
            }
        }
        let needed = scale / bound.max(1e-8);
        if cell.active
            && needed > self.coverage[cell.id]
            && (scale - bound * self.coverage[cell.id]) * luma(delta.map(f32::abs)) > 0.005
        {
            let mut chosen = self.neighbors[cell.id][0];
            for &i in &self.neighbors[cell.id] {
                if self.coverage[i] >= needed {
                    chosen = i;
                    break;
                }
                if self.coverage[i] > self.coverage[chosen] {
                    chosen = i;
                }
            }
            cell.id = chosen;
        }
        let amount = bound.min(scale / self.coverage[cell.id].max(1e-6));
        cell.ink = std::array::from_fn(|i| encode(bg[i] + delta[i] * amount));
    }

    pub fn paint(&self, dest: &mut [u8], cell: &Cell, mask: &[u8]) {
        if !cell.active {
            for p in dest.as_chunks_mut::<3>().0 {
                p.copy_from_slice(&self.background);
            }
            return;
        }
        let [r, g, b]: [&[u8; 256]; 3] =
            std::array::from_fn(|i| &self.blend[i].as_chunks::<256>().0[cell.ink[i] as usize]);
        for (p, &a) in dest.as_chunks_mut::<3>().0.iter_mut().zip(mask) {
            let a = a as usize;
            *p = [r[a], g[a], b[a]];
        }
    }
}

pub(super) fn cell(
    (sample, occupied): Sample,
    s: &Settings,
    ramp: &[char],
    palette: &Palette,
    plan: Option<&Calibration>,
) -> Cell {
    let mut rgb = sample.map(|c| ((c - 0.5) * s.contrast + 0.5 + s.brightness).clamp(0., 1.));
    let grey = rgb[0] * 0.299 + rgb[1] * 0.587 + rgb[2] * 0.114;
    rgb = rgb.map(|c| (grey + (c - grey) * s.saturation).clamp(0., 1.));
    if s.invert {
        rgb = rgb.map(|v| 1. - v);
    }
    let y = luma(rgb);
    let density = if s.gamma == 1. {
        y.clamp(0., 1.)
    } else {
        y.clamp(0., 1.).powf(s.gamma)
    };
    let id = rank(density, ramp.len());
    let active = occupied && y * 255. >= s.luminance as f32 && ramp[id] != ' ';
    let tint = palette.ink(density);
    let mut cell = Cell {
        id,
        active,
        ink: [0; 3],
    };
    let peak = rgb.into_iter().fold(1e-6, f32::max);
    if let Some(plan) = plan {
        plan.calibrate(&mut cell, rgb, y, density, tint);
        if tint.is_none() && s.color_lift != 0.12 {
            let top = cell.ink.into_iter().max().unwrap().max(1);
            let gain = peak.powf(0.12 - s.color_lift).min(255. / top as f32);
            cell.ink = cell.ink.map(|x| (x as f32 * gain).round_ties_even() as u8);
        }
    } else {
        cell.ink = tint.unwrap_or_else(|| {
            let gain = peak.powf(-s.color_lift);
            rgb.map(|x| (x * gain * 255.).round_ties_even() as u8)
        });
    }
    cell
}
