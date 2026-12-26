// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

use super::{Settings, bands};
use image::RgbImage;

pub(super) type Sample = ([f32; 3], bool);

fn taps(n: u32, dst: i64, index: i64, area: bool) -> (usize, Vec<f32>) {
    let step = n as f64 / dst as f64;
    let left = index as f64 * step;
    if !area {
        let p = (left + step * 0.5 - 0.5).clamp(0., (n - 1) as f64) as f32;
        // The reference bilinear sampler quantizes each axis to 11 fractional bits.
        let t = (p.fract() * 2048.).round_ties_even() / 2048.;
        let first = p as usize;
        return (
            first,
            if first + 1 < n as usize {
                vec![1. - t, t]
            } else {
                vec![1.]
            },
        );
    }
    let right = (left + step).min(n as f64);
    let mut first = left.floor() as usize;
    if first as f64 + 1. - left <= 1e-3 {
        first += 1;
    }
    let weights = (first..right.ceil() as usize)
        .filter_map(|i| {
            let width = right.min(i as f64 + 1.) - left.max(i as f64);
            (width > 1e-3).then_some((width / step) as f32)
        })
        .collect();
    (first, weights)
}

pub(super) fn sample(
    input: &RgbImage,
    s: &Settings,
    crop: [f64; 4],
    rows: u32,
) -> Result<Vec<Sample>, String> {
    let (iw, ih) = input.dimensions();
    if iw == 0 || ih == 0 {
        return Err("The image is empty.".into());
    }
    let [l, t, r, b] = crop;
    let x = ((l * iw as f64).round_ties_even() as u32).min(iw - 1);
    let y = ((t * ih as f64).round_ties_even() as u32).min(ih - 1);
    let w = (r * iw as f64).round_ties_even() as u32;
    let h = (b * ih as f64).round_ties_even() as u32;
    let (w, h) = (w.saturating_sub(x).max(1), h.saturating_sub(y).max(1));
    let sx = s.width as f64 / w as f64;
    let sy = s.height as f64 / h as f64;
    let scale = if s.fit == "Contain" {
        sx.min(sy)
    } else {
        sx.max(sy)
    };
    let cols = s.columns;
    let dw = ((w as f64 * scale * cols as f64 / s.width as f64).round_ties_even() as i64).max(1);
    let dh = ((h as f64 * scale * rows as f64 / s.height as f64).round_ties_even() as i64).max(1);
    let dx = ((cols as i64 - dw) as f64 * 0.5).round_ties_even() as i64;
    let dy = ((rows as i64 - dh) as f64 * 0.5).round_ties_even() as i64;
    let area = dw <= w as i64 && dh <= h as i64;
    // Materialize only the visible grid, including extreme Cover crops.
    let xs: Vec<_> = (dx.max(0)..(dx + dw).min(cols as i64))
        .map(|col| taps(w, dw, col - dx, area))
        .collect();
    let mut result = vec![([0.; 3], false); (cols * rows) as usize];
    let pixels = input.as_raw().as_chunks::<3>().0;
    let sample_rows = |first: usize, block: &mut [Sample]| {
        for (row, line) in block.chunks_exact_mut(cols as usize).enumerate() {
            let j = (row + first) as i64 - dy;
            if !(0..dh).contains(&j) {
                continue;
            }
            let (top, ys) = taps(h, dh, j, area);
            let origin = (y as usize + top) * iw as usize + x as usize;
            for (dest, (start, weights)) in line[dx.max(0) as usize..].iter_mut().zip(&xs) {
                let mut rgb = [0.; 3];
                let mut offset = origin + start;
                for &wy in &ys {
                    let mut sum = [0.; 3];
                    for (p, &wx) in pixels[offset..].iter().zip(weights) {
                        for i in 0..3 {
                            sum[i] += p[i] as f32 * wx;
                        }
                    }
                    offset += iw as usize;
                    for k in 0..3 {
                        rgb[k] += if area {
                            sum[k] * wy
                        } else {
                            // Keep two guard bits for the final half-up conversion to u8.
                            ((sum[k] * 128.) as u32 * (wy * 2048.) as u32 / 65536) as f32
                        };
                    }
                }
                let encoded = if area {
                    rgb.map(f32::round_ties_even)
                } else {
                    rgb.map(|c| (c / 4.).round())
                };
                *dest = (encoded.map(|c| c / 255.), true);
            }
        }
    };
    if u64::from(w) * u64::from(h) < 512 * 1024 {
        sample_rows(0, &mut result);
    } else {
        bands(&mut result, cols as usize, sample_rows);
    }

    if s.sharpen > 0. {
        let mut kernel =
            [-3., -2., -1., 0., 1., 2., 3.].map(|i: f32| (-i * i / (2. * 0.65 * 0.65)).exp());
        let sum = kernel.iter().sum::<f32>();
        for tap in &mut kernel {
            *tap /= sum;
        }
        let reflect = |i: i32, n: u32| {
            let n = n as i32 - 1;
            if n == 0 {
                return 0;
            }
            n - ((i.rem_euclid(2 * n)) - n).abs()
        };
        let mut blurred = vec![[0.; 3]; result.len()];
        for (idx, item) in blurred.iter_mut().enumerate() {
            for (j, &k) in kernel.iter().enumerate() {
                let x = reflect((idx % cols as usize) as i32 + j as i32 - 3, cols);
                let px = result[idx / cols as usize * cols as usize + x as usize].0;
                for i in 0..3 {
                    item[i] += k * px[i]
                }
            }
        }
        for (idx, (rgb, _)) in result.iter_mut().enumerate() {
            let mut blur = [0.; 3];
            for (j, &k) in kernel.iter().enumerate() {
                let y = reflect((idx / cols as usize) as i32 + j as i32 - 3, rows);
                let px = blurred[y as usize * cols as usize + idx % cols as usize];
                for i in 0..3 {
                    blur[i] += k * px[i]
                }
            }
            for i in 0..3 {
                rgb[i] = (rgb[i] + s.sharpen * (rgb[i] - blur[i])).clamp(0., 1.)
            }
        }
    }
    Ok(result)
}

// Match the reference's edge-normalized Lanczos-3, rounding after each axis.
pub(super) fn filters(input: usize, output: usize) -> Vec<(usize, Vec<i32>)> {
    fn sinc(x: f64) -> f64 {
        let t = x * std::f64::consts::PI;
        if x == 0. { 1. } else { t.sin() / t }
    }
    let step = input as f64 / output as f64;
    let scale = step.max(1.);
    (0..output)
        .map(|i| {
            let mid = (i as f64 + 0.5) * step;
            let first = (mid + 0.5 - 3. * scale) as usize;
            let end = ((mid + 0.5 + 3. * scale) as usize).min(input);
            let weights: Vec<_> = (first..end)
                .map(|j| {
                    let x = (j as f64 - mid + 0.5) / scale;
                    sinc(x) * sinc(x / 3.)
                })
                .collect();
            let sum = weights.iter().sum::<f64>();
            (
                first,
                weights
                    .into_iter()
                    .map(|w| (w / sum * 4_194_304.).round() as i32)
                    .collect(),
            )
        })
        .collect()
}

type Filters = Vec<(usize, Vec<i32>)>;

pub(super) struct Resize {
    from: (usize, usize),
    to: (usize, usize),
    x: Filters,
    y: Filters,
}

#[inline(always)]
fn convolve<const N: usize>(samples: &[[u8; N]], weights: &[i32]) -> [u8; N] {
    let mut value = [1 << 21; N];
    for (p, &weight) in samples.iter().zip(weights) {
        for i in 0..N {
            value[i] += weight * p[i] as i32;
        }
    }
    value.map(|v| (v >> 22).clamp(0, 255) as u8)
}

impl Resize {
    pub(super) fn new(from: (usize, usize), to: (usize, usize)) -> Self {
        let kernel = |input, output| {
            if input == output {
                Vec::new()
            } else {
                filters(input, output)
            }
        };
        Self {
            from,
            to,
            x: kernel(from.0, to.0),
            y: kernel(from.1, to.1),
        }
    }

    fn horizontal<const N: usize>(&self, src: &[u8], dest: &mut [u8]) {
        let row = src.as_chunks::<N>().0;
        for (pixel, (start, weights)) in dest.as_chunks_mut::<N>().0.iter_mut().zip(&self.x) {
            let samples = &row[*start..];
            // Fixed tap counts cover most 1:1 and slightly reduced output sizes.
            *pixel = match weights.len() {
                6 => convolve(&samples[..6], &weights[..6]),
                7 => convolve(&samples[..7], &weights[..7]),
                8 => convolve(&samples[..8], &weights[..8]),
                _ => convolve(samples, weights),
            };
        }
    }

    pub(super) fn apply<const N: usize>(&self, src: Vec<u8>) -> Vec<u8> {
        if self.from == self.to {
            return src;
        }
        let (w, _) = self.from;
        let (dw, dh) = self.to;
        let stride = dw * N;
        let mut result = super::raster_buffer(stride * dh);
        if self.y.is_empty() {
            bands(&mut result, stride, |first, block| {
                let rows = src[first * w * N..].chunks_exact(w * N);
                for (dest, row) in block.chunks_exact_mut(stride).zip(rows) {
                    self.horizontal::<N>(row, dest);
                }
            });
            return result;
        }
        let support = self
            .y
            .iter()
            .map(|(_, weights)| weights.len())
            .max()
            .unwrap();
        bands(&mut result, stride, |first, block| {
            let mut line = vec![0i32; stride];
            // Vertical windows advance monotonically. Keep only the overlapping
            // horizontal rows per band instead of another full-size frame.
            let mut cache = if self.x.is_empty() {
                Vec::new()
            } else {
                vec![0u8; support * stride]
            };
            let mut next = 0;
            for (dest, (start, coeffs)) in block.chunks_exact_mut(stride).zip(&self.y[first..]) {
                line.fill(1 << 21);
                for (y, &k) in (*start..).zip(coeffs) {
                    let raw = &src[y * w * N..(y + 1) * w * N];
                    let row = if cache.is_empty() {
                        raw
                    } else {
                        let slot = (y % support) * stride;
                        let cached = &mut cache[slot..slot + stride];
                        if y >= next {
                            self.horizontal::<N>(raw, cached);
                            next = y + 1;
                        }
                        &*cached
                    };
                    for (v, &c) in line.iter_mut().zip(row) {
                        *v += c as i32 * k;
                    }
                }
                for (out, &v) in dest.iter_mut().zip(&line) {
                    *out = (v >> 22).clamp(0, 255) as u8;
                }
            }
        });
        result
    }

    pub(super) fn rgba(&self, mut src: Vec<u8>) -> Vec<u8> {
        if self.from == self.to {
            return src;
        }
        bands(&mut src, self.from.0 * 4, |_, block| {
            for p in block.as_chunks_mut::<4>().0 {
                let alpha = p[3] as u32;
                for c in &mut p[..3] {
                    *c = ((*c as u32 * alpha + 127) / 255) as u8;
                }
            }
        });
        let mut dst = self.apply::<4>(src);
        bands(&mut dst, self.to.0 * 4, |_, block| {
            for p in block.as_chunks_mut::<4>().0 {
                let multiplier = RECIPROCAL[p[3] as usize];
                for c in &mut p[..3] {
                    *c = (((*c as u32 * multiplier) >> 16).min(255)) as u8;
                }
            }
        });
        dst
    }
}

// Q16 with upward rounding is exact for every 8-bit pair, since 255² < 2¹⁶.
const RECIPROCAL: [u32; 256] = {
    let mut factors = [1 << 16; 256];
    let mut a = 1;
    while a < 256 {
        factors[a] = (255u32 << 16).div_ceil(a as u32);
        a += 1;
    }
    factors
};

#[cfg(test)]
pub(super) fn rgba(src: Vec<u8>, from: (usize, usize), to: (usize, usize)) -> Vec<u8> {
    Resize::new(from, to).rgba(src)
}

#[test]
fn straight_alpha_matches_division() {
    for (a, &multiplier) in RECIPROCAL.iter().enumerate() {
        for c in 0..=255u32 {
            let want = (c * 255).checked_div(a as u32).unwrap_or(c).min(255);
            assert_eq!(((c * multiplier) >> 16).min(255), want);
        }
    }
}
