// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

//! The empty canvas. Only the rows below the waterline need repainting.
use image::RgbImage;

const RAMP: &[u8] = b".:-~=+*/\\#%Mx";
const SUN: f32 = 0.015;
const GOLD: [f32; 3] = [241., 198., 151.];

#[derive(Default)]
pub struct Landscape {
    cell: usize,
    masks: Vec<u8>,
}

fn smooth(t: f32) -> f32 {
    let v = t.clamp(0., 1.);
    v * v * (3. - 2. * v)
}

fn ridge(x: f32, points: &[(f32, f32)]) -> (f32, bool) {
    let i = points.partition_point(|&(u, _)| u < x);
    let (a, low) = points[i - 1];
    let (b, high) = points[i];
    (low + (high - low) * (x - a) / (b - a), high > low)
}

// Coordinates are fractions of the scene width. Positive y is height above the lake.
fn sky(x: f32, y: f32) -> (u8, f32) {
    let (peaks, rising) = ridge(
        x,
        &[
            (-0.5, 0.035),
            (-0.40, 0.084),
            (-0.36, 0.066),
            (-0.29, 0.125),
            (-0.26, 0.115),
            (-0.17, 0.198),
            (-0.095, 0.121),
            (-0.072, 0.125),
            (0.023, 0.046),
            (0.093, 0.108),
            (0.12, 0.10),
            (0.216, 0.165),
            (0.30, 0.089),
            (0.34, 0.11),
            (0.5, 0.024),
        ],
    );
    let peaks = peaks + 0.005 * (x * 171.).sin() + 0.003 * (x * 362.).cos();
    let near = ridge(
        x,
        &[
            (-0.5, 0.096),
            (-0.34, 0.059),
            (-0.31, 0.066),
            (-0.17, 0.027),
            (-0.13, 0.032),
            (0.03, 0.002),
            (0.19, 0.044),
            (0.24, 0.039),
            (0.39, 0.080),
            (0.5, 0.053),
        ],
    )
    .0 + 0.004 * (x * 110.).sin();
    if y < near {
        let line = (near - y) * 55.;
        let c = if line < 0.48 {
            b'+'
        } else if line < 1.1 {
            b':'
        } else {
            b'.'
        };
        return (c, 0.18 + 0.31 * (-line).exp());
    }
    let depth = peaks - y;
    if depth > 0. {
        let face = (x.abs() + y * 0.72) * 148. + (x * 64. - y * 17.).sin() * 2.;
        let fold = (face + (x * 127. - y * 81.).sin()).sin() * 0.5 + 0.5;
        let sunlit = (x > 0.) == rising;
        let ink = 0.21 + (if sunlit { 0.49 } else { 0.27 } + fold * 0.49) * (-depth * 15.).exp();
        let c = if depth < 0.009 {
            if rising { b'/' } else { b'\\' }
        } else {
            b".::+x%#M"[((ink * 7.5) as usize).min(7)]
        };
        return (c, ink);
    }
    let radius = (x - SUN).hypot(y - 0.149);
    if radius < 0.126 {
        let rim = smooth((0.126 - radius) / 0.018);
        let c = if rim < 0.42 {
            b'+'
        } else if rim < 0.84 {
            b'*'
        } else {
            b'#'
        };
        return (c, (0.77 + y * 1.45) * (0.74 + rim * 0.26));
    }
    let light = (-(radius - 0.126) * 23.).exp() * 0.57 + 0.24 * (-depth.abs() * 23.).exp();
    (
        if light > 0.24 { b':' } else { b'.' },
        light * smooth((0.3 - y) / 0.044),
    )
}

fn water(x: f32, y: f32, phase: f32) -> (u8, f32) {
    let swell = (y * 160. - phase * 2. + x * 7.).sin();
    let ripple = (x * 53. + y * 362. + phase * 3. + swell).cos();
    let crest = 0.5 + 0.5 * (y * 320. + phase * 2. + ripple * 2.2).sin();
    let dx = x - SUN + swell * (0.018 + y * 0.21) + ripple * 0.022;
    let width = 0.051 + y * 0.25 + 0.036 * crest;
    let gold = (-(dx / width).powi(2)).exp();
    let glint = (x * 96. + y * 435. + phase + ripple * 2.).cos() * 0.5 + 0.5;
    let light = (0.10 + 0.51 * crest * glint + gold * (0.34 + 0.72 * crest + 0.12 * glint))
        * smooth((0.17 - y) / 0.074)
        * smooth((0.48 - x.abs() - 0.85 * y) / 0.17);
    let density = ((x * 87. + y * 435.).sin() + 1.) * 0.5 + 1.5 * (-(x - SUN).abs() * 9.).exp();
    let c = if y < 0.012 {
        b'='
    } else {
        b".-~=+*"[((density * 2.3) as usize).min(5)]
    };
    (c, light)
}

impl Landscape {
    /// Render the sky once per size, or the lake at the given phase in degrees.
    pub fn draw(&mut self, pixels: i32, degrees: Option<f32>) -> Result<RgbImage, String> {
        let phase = degrees.map(f32::to_radians);
        let target = pixels.clamp(128, 3072) as usize;
        let cw = ((target + 64) / 128).max(4);
        let ch = (cw * 8 + 2) / 5;
        if cw != self.cell {
            let ramp: Vec<_> = RAMP.iter().map(|&c| char::from(c)).collect();
            self.masks = super::atlas::build(&crate::platform::font()?, &ramp, cw, ch, false)?;
            self.cell = cw;
        }
        let cols = target / cw;
        let width = cols * cw;
        let rows = (width * if phase.is_some() { 17 } else { 30 }) / (100 * ch);
        let mut frame =
            RgbImage::from_pixel(width as u32, (rows * ch) as u32, image::Rgb([10, 10, 11]));
        for row in 0..rows {
            let depth = phase.map_or(rows - row - 1, |_| row);
            let y = (depth as f32 + 0.5) * ch as f32 / width as f32;
            for col in 0..cols {
                let x = (col as f32 + 0.5) / cols as f32 - 0.5;
                let (glyph, level) = match phase {
                    Some(angle) => water(x, y, angle),
                    None => sky(x, y),
                };
                let ink = level * smooth((0.5 - x.abs()) / 0.115);
                if ink < 0.025 {
                    continue;
                }
                let index = RAMP
                    .iter()
                    .position(|&b| b == glyph)
                    .expect("known landscape glyph");
                let mask = &self.masks[index * cw * ch..];
                let rgb = GOLD.map(|v| {
                    ((v - 10.) * ink * (1. + (ink - 1.) * (241. - v) / 180.)).min(244.) as u16
                });
                for (line, strip) in mask.chunks_exact(cw).take(ch).enumerate() {
                    let start = ((row * ch + line) * width + col * cw) * 3;
                    let line = &mut frame.as_mut()[start..start + cw * 3];
                    for (dst, &a) in line.as_chunks_mut::<3>().0.iter_mut().zip(strip) {
                        for (out, v) in dst.iter_mut().zip(rgb) {
                            *out += (v * a as u16 / 255) as u8;
                        }
                    }
                }
            }
        }
        Ok(frame)
    }
}

#[test]
fn ripples_are_continuous_and_the_sky_is_still() {
    assert!(RAMP.is_ascii());
    let mut scene = Landscape::default();
    for width in [250, 720, 1440] {
        let sky = scene.draw(width, None).unwrap();
        let start = scene.draw(width, Some(0.)).unwrap();
        assert_eq!(sky.width(), start.width());
        assert_eq!(sky, scene.draw(width, None).unwrap());
        assert_ne!(start, scene.draw(width, Some(1.)).unwrap());
        let end = scene.draw(width, Some(360.)).unwrap();
        assert!(
            start
                .iter()
                .zip(end.iter())
                .all(|(a, b)| a.abs_diff(*b) <= 1)
        );
    }
}
