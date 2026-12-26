// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

use crate::render::{self, Settings};
use image::{
    DynamicImage, ImageDecoder, ImageFormat, ImageReader, RgbImage, imageops::FilterType,
    metadata::Orientation,
};
use std::{
    fs::File,
    io::{BufRead, BufReader, BufWriter, Read, Seek, SeekFrom},
    path::Path,
};

const DECODE_BYTES: u64 = 384 << 20;

// The WebP adapter doesn't forward image::Limits to its metadata reader.
// Validate RIFF offsets before allocating, and handle both common EXIF envelopes.
pub(crate) fn webp_orientation(file: &mut BufReader<File>) -> Result<Orientation, String> {
    let err = |e: std::io::Error| e.to_string();
    let header = file.fill_buf().map_err(err)?;
    let length = header.get(4..8).ok_or("Missing WebP header.")?;
    let end = 8 + u64::from(u32::from_le_bytes(length.try_into().unwrap()));
    let has_exif =
        header.get(12..16) == Some(b"VP8X") && header.get(20).is_some_and(|flags| flags & 8 != 0);
    if end < 20 || end > file.get_ref().metadata().map_err(err)?.len() {
        return Err("Invalid or truncated WebP container.".into());
    }
    if !has_exif {
        return Ok(Orientation::NoTransforms);
    }
    let mut pos = 12;
    while pos + 8 <= end {
        file.seek(SeekFrom::Start(pos)).map_err(err)?;
        let mut chunk = [0; 8];
        file.read_exact(&mut chunk).map_err(err)?;
        let len = u64::from(u32::from_le_bytes(chunk[4..].try_into().unwrap()));
        pos += 8 + len + len % 2;
        if pos > end {
            return Err("Invalid WebP chunk size.".into());
        }
        if &chunk[..4] == b"EXIF" {
            // Only the first IFD is needed. Ignore unusually large metadata tails.
            let mut data = vec![0; len.min(16 << 20) as usize];
            file.read_exact(&mut data).map_err(err)?;
            file.rewind().map_err(err)?;
            let tiff = data.strip_prefix(b"Exif\0\0").unwrap_or(&data);
            return Ok(Orientation::from_exif_chunk(tiff).unwrap_or(Orientation::NoTransforms));
        }
    }
    Err("Missing WebP EXIF chunk.".into())
}

// The decoders can return pixels for a partial download. Don't publish those pixels.
fn check_end(file: &mut BufReader<File>, format: ImageFormat) -> std::io::Result<()> {
    use std::io::{Error, ErrorKind};
    match format {
        ImageFormat::Png => {
            file.seek(SeekFrom::End(-12))?;
            let mut end = [0; 12];
            file.read_exact(&mut end)?;
            if &end != b"\0\0\0\0IEND\xaeB\x60\x82" {
                return Err(Error::new(ErrorKind::InvalidData, "Missing PNG end chunk"));
            }
        }
        ImageFormat::Jpeg => {
            // A motion photo can have data after EOI. Skip EXIF thumbnails and escaped bytes.
            loop {
                file.skip_until(0xff)?;
                let mut code = [0xff];
                while code[0] == 0xff {
                    file.read_exact(&mut code)?;
                }
                match code[0] {
                    0xd9 => break,
                    0 | 1 | 0xd0..=0xd8 => continue,
                    _ => {
                        let mut bytes = [0; 2];
                        file.read_exact(&mut bytes)?;
                        let length = u16::from_be_bytes(bytes).checked_sub(2).ok_or_else(|| {
                            Error::new(ErrorKind::InvalidData, "Invalid JPEG marker")
                        })?;
                        file.seek_relative(length.into())?;
                    }
                }
            }
        }
        _ => return Ok(()),
    }
    file.rewind()
}

pub fn decode(path: &Path) -> Result<RgbImage, String> {
    let mut file =
        BufReader::new(File::open(path).map_err(|e| format!("Cannot read image ({e})"))?);
    let format = image::guess_format(file.fill_buf().map_err(|e| e.to_string())?)
        .map_err(|_| "Unrecognized image. Choose a PNG, JPEG, BMP, GIF or WebP file.")?;
    // The JPEG decoder buffers its entire input before applying pixel limits.
    if format == ImageFormat::Jpeg
        && file.get_ref().metadata().map_err(|e| e.to_string())?.len() > DECODE_BYTES
    {
        return Err("Use a JPEG file of at most 384 MiB.".into());
    }
    check_end(&mut file, format).map_err(|e| format!("Incomplete {format:?} image ({e})"))?;
    let webp = (format == ImageFormat::WebP)
        .then(|| webp_orientation(&mut file))
        .transpose()?;
    let mut reader = ImageReader::with_format(file, format);
    let mut limits = image::Limits::default();
    limits.max_image_width = Some(16384);
    limits.max_image_height = Some(16384);
    limits.max_alloc = Some(DECODE_BYTES);
    reader.limits(limits);
    let mut decoder = reader
        .into_decoder()
        .map_err(|e| format!("Unsupported image ({e})"))?;
    let (width, height) = decoder.dimensions();
    if width == 0 || height == 0 || u64::from(width) * u64::from(height) > 48_000_000 {
        return Err("Use an image of at most 48 megapixels.".into());
    }
    let orientation = match webp {
        Some(orientation) => orientation,
        None => decoder.orientation().map_err(|e| e.to_string())?,
    };
    let mut image = DynamicImage::from_decoder(decoder).map_err(|e| e.to_string())?;
    image.apply_orientation(orientation);
    let rgb = if image.color().has_alpha() {
        let rgba = image.into_rgba8();
        RgbImage::from_fn(rgba.width(), rgba.height(), |x, y| {
            let [r, g, b, a] = rgba.get_pixel(x, y).0;
            image::Rgb([r, g, b].map(|c| ((u16::from(c) * u16::from(a) + 127) / 255) as u8))
        })
    } else {
        image.into_rgb8()
    };
    if rgb.width().max(rgb.height()) <= 4096 {
        Ok(rgb)
    } else {
        Ok(DynamicImage::ImageRgb8(rgb)
            .resize(4096, 4096, FilterType::Lanczos3)
            .into_rgb8())
    }
}

pub fn auto_size(s: &mut Settings, image: &RgbImage) -> Result<(), String> {
    canvas(s, "Auto (sharp)", image.dimensions())
}

pub fn canvas(s: &mut Settings, preset: &str, (w, h): (u32, u32)) -> Result<(), String> {
    if w == 0 || h == 0 {
        return Err("The source canvas is empty.".into());
    }
    let [l, t, r, b] = s.crop_bounds()?;
    let pixels = |n: u32, lo: f64, hi: f64| {
        ((n as f64 * hi).round_ties_even() - (n as f64 * lo).round_ties_even()).max(1.) as u32
    };
    let (w, h) = (pixels(w, l, r), pixels(h, t, b));
    (s.width, s.height) = match preset {
        "Auto (sharp)" => render::sharp_size(w, h, s.columns, s.font_ratio),
        "Original size" => {
            let f = 1_f64
                .min(4096. / w.max(h) as f64)
                .min((8_847_360. / w as f64 / h as f64).sqrt());
            (
                ((w as f64 * f) as u32).max(1),
                ((h as f64 * f) as u32).max(1),
            )
        }
        "Square (720 × 720)" => (720, 720),
        "HD (1280 × 720)" => (1280, 720),
        "Full HD (1920 × 1080)" => (1920, 1080),
        "Portrait Full HD (1080 × 1920)" => (1080, 1920),
        "Custom" => (s.width, s.height),
        _ => return Err("Unknown canvas preset.".into()),
    };
    Ok(())
}

pub enum Output<'a> {
    Text(&'a str),
    Png(&'a DynamicImage),
}

pub fn write(draft: &Path, out: Output<'_>) -> Result<(), String> {
    let _write = crate::profile::span("still_write_us");
    match out {
        Output::Text(text) => {
            std::fs::write(draft, text.replace('\n', "\r\n")).map_err(|e| e.to_string())
        }
        Output::Png(image) => {
            let file = BufWriter::new(File::create(draft).map_err(|e| e.to_string())?);
            let mut encoder = png::Encoder::new(file, image.width(), image.height());
            encoder.set_color(match image.color() {
                image::ColorType::Rgb8 => png::ColorType::Rgb,
                image::ColorType::Rgba8 => png::ColorType::Rgba,
                _ => return Err("Expected RGB or RGBA render output.".into()),
            });
            encoder.set_compression(png::Compression::Fast);
            encoder.set_filter(png::Filter::Adaptive);
            let mut writer = encoder.write_header().map_err(|e| e.to_string())?;
            writer
                .write_image_data(image.as_bytes())
                .map_err(|e| e.to_string())?;
            // Explicitly check the IEND and buffered write, including a late disk error.
            writer.finish().map_err(|e| e.to_string())
        }
    }
}

/// Render the same crop and physical fit as the ASCII half of Compare.
pub fn original(input: &RgbImage, s: &Settings, w: u32, h: u32) -> RgbImage {
    let [l, t, r, b] = s
        .crop_bounds()
        .expect("Only validated render settings are displayed");
    let bound = |v: f64, size: u32| (v * size as f64).round_ties_even() as u32;
    let (mut x, mut y) = (
        bound(l, input.width()).min(input.width() - 1),
        bound(t, input.height()).min(input.height() - 1),
    );
    let (mut cw, mut ch) = (
        (bound(r, input.width()) - x).max(1),
        (bound(b, input.height()) - y).max(1),
    );
    if s.fit == "Cover" {
        let scale = (cw as f64 / w as f64).min(ch as f64 / h as f64);
        let (a, b) = (bound(scale, w).max(1), bound(scale, h).max(1));
        x += (cw - a) / 2;
        y += (ch - b) / 2;
        cw = a;
        ch = b;
    }
    let scale = (w as f64 / cw as f64).min(h as f64 / ch as f64);
    let (dw, dh) = if s.fit == "Cover" {
        (w, h)
    } else {
        (bound(scale, cw).max(1), bound(scale, ch).max(1))
    };
    let crop = image::imageops::crop_imm(input, x, y, cw, ch);
    let fitted = image::imageops::resize(&*crop, dw, dh, FilterType::Triangle);
    if (dw, dh) == (w, h) {
        return fitted;
    }
    let mut result = RgbImage::new(w, h);
    image::imageops::replace(
        &mut result,
        &fitted,
        ((w - dw) / 2).into(),
        ((h - dh) / 2).into(),
    );
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use image::{
        ExtendedColorType, ImageEncoder,
        codecs::{jpeg::JpegEncoder, webp::WebPEncoder},
    };
    use std::fs;

    #[test]
    fn camera_orientation_transparency_and_damaged_images() {
        let path = std::env::temp_dir().join(format!("still-{}.draft", std::process::id()));
        // Little-endian TIFF orientation 8, a counter-clockwise quarter turn.
        let exif = b"II*\0\x08\0\0\0\x01\0\x12\x01\x03\0\x01\0\0\0\x08\0\0\0\0\0\0\0";
        let pixels = [255, 0, 0, 0, 0, 255];
        let mut jpeg = JpegEncoder::new(File::create(&path).unwrap());
        jpeg.set_exif_metadata(exif.to_vec()).unwrap();
        jpeg.write_image(&pixels, 2, 1, ExtendedColorType::Rgb8)
            .unwrap();
        assert_eq!(decode(&path).unwrap().dimensions(), (1, 2));
        let mut photo = fs::read(&path).unwrap();
        photo.pop();
        fs::write(&path, &photo).unwrap();
        assert!(decode(&path).is_err());
        photo.extend_from_slice(b"\xd9trailing data");
        fs::write(&path, photo).unwrap();
        assert_eq!(decode(&path).unwrap().dimensions(), (1, 2));
        for data in [exif.to_vec(), [b"Exif\0\0".as_slice(), exif].concat()] {
            let mut webp = WebPEncoder::new_lossless(File::create(&path).unwrap());
            webp.set_exif_metadata(data).unwrap();
            webp.write_image(&pixels, 2, 1, ExtendedColorType::Rgb8)
                .unwrap();
            let rotated = decode(&path).unwrap();
            assert_eq!(rotated.dimensions(), (1, 2));
            assert_eq!(rotated.as_raw(), &[0, 0, 255, 255, 0, 0]);
        }
        let rgba = image::RgbaImage::from_raw(2, 1, vec![255, 0, 0, 0, 0, 255, 1, 128]).unwrap();
        write(&path, Output::Png(&rgba.clone().into())).unwrap();
        let bytes = fs::read(&path).unwrap();
        assert_eq!(image::load_from_memory(&bytes).unwrap().into_rgba8(), rgba);
        assert_eq!(decode(&path).unwrap().as_raw(), &[0, 0, 0, 0, 128, 1]);
        fs::write(&path, &bytes[..bytes.len() - 1]).unwrap();
        assert!(decode(&path).is_err());
        fs::write(&path, &bytes[..bytes.len() / 2]).unwrap();
        assert!(decode(&path).is_err());
        write(&path, Output::Text("ab\ncd")).unwrap();
        assert_eq!(fs::read(&path).unwrap(), b"ab\r\ncd");
        assert!(decode(&path).is_err());
        fs::remove_file(path).unwrap();
    }
}
