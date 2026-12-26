// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

use super::resample::Resize;
use freetype::{Library, bitmap::PixelMode, face::LoadFlag};
use std::path::Path;

pub(super) fn build(
    font: &Path,
    ramp: &[char],
    cw: usize,
    ch: usize,
    normalize: bool,
) -> Result<Vec<u8>, String> {
    let ft = Library::init().map_err(|e| e.to_string())?;
    let data = std::fs::read(font).map_err(|e| format!("Cannot read font: {e}"))?;
    let face = ft.new_memory_face(data, 0).map_err(|e| e.to_string())?;
    let (aw, ah) = (cw * 3, ch * 3);
    let size = (ah as f64 * 0.88).round_ties_even() as u32;
    face.set_pixel_sizes(0, size.max(8))
        .map_err(|e| e.to_string())?;

    // Use one hinted advance and baseline for the entire ramp, including descenders.
    let (mut advance, mut top, mut descent) = (1, 0, 0);
    for &ch in ramp {
        face.load_char(ch as usize, LoadFlag::DEFAULT)
            .map_err(|e| e.to_string())?;
        let glyph = face.glyph();
        let metrics = glyph.metrics();
        advance = advance.max((glyph.advance().x + 63) / 64);
        top = top.max(metrics.horiBearingY / 64);
        descent = descent.max((metrics.height - metrics.horiBearingY) / 64);
    }
    let width = advance as usize;
    let height = (top + descent).max(1) as usize;
    if width > 8192 || height > 8192 || width * height > 16_777_216 {
        return Err("The glyph metrics exceed the raster limit.".into());
    }
    let factor = (aw as f64 / width as f64).min(ah as f64 * 0.92 / height as f64);
    let nw = ((width as f64 * factor).round_ties_even() as usize).clamp(1, aw);
    let nh = ((height as f64 * factor).round_ties_even() as usize).clamp(1, ah);
    let resize = Resize::new((width, height), (nw, nh));
    let mut tile = vec![0u8; aw * ah];
    let mut ink = Vec::with_capacity(ramp.len() * cw * ch);
    let transfer: [f32; 256] = std::array::from_fn(|a| 255. * (a as f32 / 255.).powf(0.76));
    for &ch in ramp {
        face.load_char(ch as usize, LoadFlag::RENDER)
            .map_err(|e| e.to_string())?;
        let glyph = face.glyph();
        let bitmap = glyph.bitmap();
        let mut raster = vec![0; width * height];
        if bitmap.width() > 0 && bitmap.rows() > 0 {
            if bitmap.pitch() < bitmap.width()
                || !matches!(bitmap.pixel_mode(), Ok(PixelMode::Gray))
            {
                return Err("The selected font has unsupported bitmap glyphs.".into());
            }
            let left = glyph.bitmap_left() as isize;
            let y0 = top as isize - glyph.bitmap_top() as isize;
            let pitch = bitmap.pitch() as usize;
            for (row, bytes) in bitmap.buffer().chunks_exact(pitch).enumerate() {
                let y = (y0 + row as isize) as usize;
                if y >= height {
                    continue;
                }
                for (col, &value) in bytes[..bitmap.width() as usize].iter().enumerate() {
                    let x = (left + col as isize) as usize;
                    if x < width {
                        raster[y * width + x] = value;
                    }
                }
            }
        }
        let scaled = resize.apply::<1>(raster);
        for (row, data) in scaled.chunks_exact(nw).enumerate() {
            let at = (row + (ah - nh) / 2) * aw + (aw - nw) / 2;
            tile[at..at + nw].copy_from_slice(data);
        }
        for band in tile.chunks_exact(3 * aw) {
            for x in (0..aw).step_by(3) {
                let total: u16 = band
                    .chunks_exact(aw)
                    .flat_map(|r| &r[x..x + 3])
                    .map(|b| *b as u16)
                    .sum();
                let alpha = (total + 4) / 9;
                ink.push(transfer[alpha as usize]);
            }
        }
    }
    let mut gain = 1.;
    if normalize {
        let nonspace = &ink[cw * ch..];
        let (mut lo, mut hi) = (0.7, 2.);
        for _ in 0..12 {
            let mid = (lo + hi) / 2.;
            let sum: f64 = nonspace.iter().map(|x| (x * mid).min(255.) as f64).sum();
            if sum < 0.15 * 255. * nonspace.len() as f64 {
                lo = mid
            } else {
                hi = mid
            }
        }
        gain = (lo + hi) / 2.;
    }
    Ok(ink
        .into_iter()
        .map(|x| (x * gain).round_ties_even() as u8)
        .collect())
}
