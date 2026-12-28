// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

//! One sequential decode, indexed seeks and streaming GIF/APNG output.
use crate::{
    platform::require_space,
    timing::{MAX_FRAMES, Plan, Time, Timeline, add, ticks},
};
use image::{
    AnimationDecoder, DynamicImage, ImageDecoder, ImageFormat, RgbImage, Rgba, RgbaImage,
    codecs::{gif::GifDecoder, webp::WebPDecoder},
    metadata::Orientation,
};
use std::{
    collections::HashMap,
    fs::{self, File},
    io::{BufRead, BufReader, BufWriter, Seek, SeekFrom, Write},
    path::Path,
    sync::{
        Arc,
        atomic::{AtomicBool, AtomicU64, Ordering},
    },
};

const CACHE_BYTES: usize = 24 << 20;
const MAX_PIXELS: u64 = 4096 * 2160;

fn err(error: impl std::fmt::Display) -> String {
    error.to_string()
}
fn check(cancel: &AtomicBool) -> Result<(), String> {
    if cancel.load(Ordering::Relaxed) {
        Err("Cancelled.".into())
    } else {
        Ok(())
    }
}
fn check_size(w: u32, h: u32) -> Result<(), String> {
    if w == 0 || h == 0 || u64::from(w) * u64::from(h) > MAX_PIXELS || w.max(h) > 16384 {
        return Err("The animation exceeds the canvas limit.".into());
    }
    Ok(())
}

pub fn is_animated(path: &Path) -> Result<bool, String> {
    let mut file = BufReader::new(File::open(path).map_err(err)?);
    match image::guess_format(file.fill_buf().map_err(err)?) {
        Ok(ImageFormat::Gif) => {
            let mut opts = gif::DecodeOptions::new();
            opts.skip_frame_decoding(true);
            opts.check_frame_consistency(true);
            let mut decoder = opts.read_info(file).map_err(err)?;
            // Read only descriptors. A single-frame GIF has the still-image limits.
            decoder
                .next_frame_info()
                .map_err(err)?
                .ok_or("The GIF contains no image.")?;
            Ok(decoder.next_frame_info().map_err(err)?.is_some())
        }
        Ok(ImageFormat::Png) => Ok(png::Decoder::new(file)
            .read_info()
            .map_err(|e| format!("Cannot read the PNG header ({e})."))?
            .info()
            .animation_control
            .is_some()),
        Ok(ImageFormat::WebP) => Ok(WebPDecoder::new(file).map_err(err)?.has_animation()),
        _ => Ok(false),
    }
}

// Only cache entries beyond the RAM budget go to a private, lossless frame file.
// A reverse seek reads one image rather than replaying the animation from frame 0.
struct Spool {
    file: File,
}
impl Spool {
    fn new(dir: &Path) -> Result<Self, String> {
        static NEXT: AtomicU64 = AtomicU64::new(0);
        for parent in std::path::absolute(dir).map_err(err)?.ancestors() {
            let metadata = match parent.symlink_metadata() {
                Ok(m) => m,
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => continue,
                Err(e) => return Err(err(e)),
            };
            #[cfg(windows)]
            let redirected = std::os::windows::fs::MetadataExt::file_attributes(&metadata)
                & windows_sys::Win32::Storage::FileSystem::FILE_ATTRIBUTE_REPARSE_POINT
                != 0;
            #[cfg(not(windows))]
            let redirected = metadata.is_symlink();
            if redirected {
                return Err("Use a local frame cache without redirected directories.".into());
            }
        }
        fs::create_dir_all(dir).map_err(err)?;
        let path = dir.join(format!(
            ".ashenmere-{}-{}.frames",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        let mut options = File::options();
        options.create_new(true).read(true).write(true);
        #[cfg(windows)]
        {
            use std::os::windows::fs::OpenOptionsExt;
            use windows_sys::Win32::Storage::FileSystem::FILE_FLAG_DELETE_ON_CLOSE;
            options
                .share_mode(0)
                .custom_flags(FILE_FLAG_DELETE_ON_CLOSE);
        }
        let file = options.open(&path).map_err(err)?;
        #[cfg(not(windows))]
        fs::remove_file(&path).map_err(err)?;
        Ok(Self { file })
    }
}

enum Cached {
    Memory(DynamicImage),
    Disk(u64),
}

#[derive(Default)]
struct Cache {
    entries: Vec<Cached>,
    bytes: usize,
    spool: Option<Spool>,
}

impl Cache {
    fn store(&mut self, dir: &Path, image: DynamicImage) -> Result<usize, String> {
        let len = image.as_bytes().len();
        let entry = if self.bytes + len <= CACHE_BYTES {
            self.bytes += len;
            Cached::Memory(image)
        } else {
            if self.spool.is_none() {
                self.spool = Some(Spool::new(dir)?);
            }
            require_space(dir, len as u64 + (1 << 20))?;
            let file = &mut self.spool.as_mut().unwrap().file;
            let position = file.seek(SeekFrom::End(0)).map_err(err)?;
            let mut writer = BufWriter::new(file);
            let mut config = png::Encoder::new(&mut writer, image.width(), image.height());
            config.set_color(if image.color().has_alpha() {
                png::ColorType::Rgba
            } else {
                png::ColorType::Rgb
            });
            config.set_compression(png::Compression::Fastest);
            let mut png = config.write_header().map_err(err)?;
            png.write_image_data(image.as_bytes()).map_err(err)?;
            png.finish().map_err(err)?;
            writer.flush().map_err(err)?;
            Cached::Disk(position)
        };
        let index = self.entries.len();
        self.entries.push(entry);
        Ok(index)
    }

    fn get(&mut self, index: usize) -> Result<DynamicImage, String> {
        match self.entries.get(index).ok_or("Unknown animation frame.")? {
            Cached::Memory(image) => Ok(image.clone()),
            Cached::Disk(position) => {
                let file = &mut self.spool.as_mut().unwrap().file;
                file.seek(SeekFrom::Start(*position)).map_err(err)?;
                let decoder =
                    image::codecs::png::PngDecoder::new(BufReader::new(file)).map_err(err)?;
                let (w, h) = decoder.dimensions();
                check_size(w, h)?;
                DynamicImage::from_decoder(decoder).map_err(err)
            }
        }
    }
}

pub struct Animation {
    pub width: u32,
    pub height: u32,
    pub timeline: Timeline,
    cache: Cache,
    cancel: Arc<AtomicBool>,
}

impl Animation {
    pub fn open(path: &Path, cancel: Arc<AtomicBool>, scratch: &Path) -> Result<Self, String> {
        check(&cancel)?;
        let mut file = BufReader::new(File::open(path).map_err(err)?);
        let mut cache = Cache::default();
        let mut pts = Vec::new();
        let mut elapsed = Time::from_integer(0);
        let mut size = (0, 0);
        let mut append =
            |rgba: &RgbaImage, delay: Time, orientation: Orientation| -> Result<(), String> {
                check(&cancel)?;
                if pts.len() >= MAX_FRAMES {
                    return Err("Too many animation frames.".into());
                }
                let (w, h) = rgba.dimensions();
                check_size(w, h)?;
                let mut rgb = RgbImage::new(w, h);
                for (p, src) in rgb.pixels_mut().zip(rgba.pixels()) {
                    let [r, g, b, a] = src.0;
                    p.0 = [r, g, b].map(|v| ((v as u16 * a as u16 + 127) / 255) as u8);
                }
                let mut image = DynamicImage::ImageRgb8(rgb);
                // Frame offsets and disposal always operate on the unrotated canvas.
                image.apply_orientation(orientation);
                size = (image.width(), image.height());
                if w.max(h) > 1920 {
                    image = image.resize(1920, 1920, image::imageops::FilterType::CatmullRom);
                }
                cache.store(scratch, image)?;
                pts.push(elapsed);
                elapsed = add(elapsed, delay);
                Ok(())
            };

        match image::guess_format(file.fill_buf().map_err(err)?).map_err(err)? {
            ImageFormat::Png => decode_apng(file, &cancel, &mut append)?,
            format => {
                let (size, frames, orientation) = match format {
                    ImageFormat::Gif => {
                        let mut decoder = GifDecoder::new(file).map_err(err)?;
                        let mut limits = image::Limits::default();
                        limits.max_alloc = Some(128 << 20);
                        decoder.set_limits(limits).map_err(err)?;
                        (
                            decoder.dimensions(),
                            decoder.into_frames(),
                            Orientation::NoTransforms,
                        )
                    }
                    ImageFormat::WebP => {
                        let orientation = crate::still::webp_orientation(&mut file)?;
                        let decoder = WebPDecoder::new(file).map_err(err)?;
                        if !decoder.has_animation() {
                            return Err("Expected an animated WebP.".into());
                        }
                        (decoder.dimensions(), decoder.into_frames(), orientation)
                    }
                    _ => return Err("Expected GIF, APNG or animated WebP.".into()),
                };
                check_size(size.0, size.1)?;
                for frame in frames {
                    let frame = frame.map_err(err)?;
                    let (n, d) = frame.delay().numer_denom_ms();
                    let delay = if n == 0 {
                        Time::new(1, 100)
                    } else {
                        Time::new(n as i64, d as i64 * 1000)
                    };
                    append(frame.buffer(), delay, orientation)?;
                }
            }
        }
        check(&cancel)?;
        Ok(Self {
            width: size.0,
            height: size.1,
            timeline: Timeline::new(pts, elapsed)?,
            cache,
            cancel,
        })
    }

    pub fn frame(&mut self, index: usize) -> Result<RgbImage, String> {
        check(&self.cancel)?;
        let image = self.cache.get(index)?;
        check(&self.cancel)?;
        Ok(image.into_rgb8())
    }
}

// Straight-alpha source-over. Preserve the unassociated channels until flattening.
fn over(dst: Rgba<u8>, src: Rgba<u8>) -> Rgba<u8> {
    let a = src[3] as u32 * 255;
    let b = dst[3] as u32 * (255 - src[3] as u32);
    let alpha = a + b;
    if alpha == 0 {
        return dst;
    }
    let mut out = src;
    for i in 0..3 {
        out[i] = ((src[i] as u32 * a + dst[i] as u32 * b + alpha / 2) / alpha) as u8;
    }
    out[3] = ((alpha + 127) / 255) as u8;
    out
}

fn decode_apng(
    file: BufReader<File>,
    cancel: &AtomicBool,
    append: &mut impl FnMut(&RgbaImage, Time, Orientation) -> Result<(), String>,
) -> Result<(), String> {
    let mut decoder = png::Decoder::new(file);
    decoder.set_transformations(png::Transformations::normalize_to_color8());
    let mut reader = decoder.read_info().map_err(err)?;
    let info = reader.info();
    let (width, height) = (info.width, info.height);
    check_size(width, height)?;
    let orientation = info
        .exif_metadata
        .as_deref()
        .and_then(Orientation::from_exif_chunk)
        .unwrap_or(Orientation::NoTransforms);
    let count = info
        .animation_control
        .ok_or("Expected an animated PNG.")?
        .num_frames;
    if count == 0 || count as usize > MAX_FRAMES {
        return Err("Invalid APNG frame count.".into());
    }
    let mut canvas = RgbaImage::new(width, height);
    let mut raw = vec![
        0;
        reader
            .output_buffer_size()
            .ok_or("APNG frame is too large.")?
    ];
    if info.frame_control.is_none() {
        // A separate default image is a poster, not part of the animation.
        reader.next_frame(&mut raw).map_err(err)?;
    }
    for _ in 0..count {
        check(cancel)?;
        let patch = reader.next_frame(&mut raw).map_err(err)?;
        let ctrl = reader
            .info()
            .frame_control
            .ok_or("Missing APNG frame control.")?;
        let (x, y, w, h) = (ctrl.x_offset, ctrl.y_offset, ctrl.width, ctrl.height);
        if w > width
            || h > height
            || x > width - w
            || y > height - h
            || (w, h) != (patch.width, patch.height)
        {
            return Err("APNG frame outside the canvas.".into());
        }
        let previous = (ctrl.dispose_op == png::DisposeOp::Previous).then(|| canvas.clone());
        let channels = patch.color_type.samples();
        let stride = if reader.info().interlaced {
            width as usize * channels
        } else {
            patch.line_size
        };
        for row in 0..h {
            check(cancel)?;
            let start = row as usize * stride;
            for (col, pixel) in raw[start..start + w as usize * channels]
                .chunks_exact(channels)
                .enumerate()
            {
                let src = Rgba(match *pixel {
                    [l] => [l, l, l, 255],
                    [l, a] => [l, l, l, a],
                    [r, g, b] => [r, g, b, 255],
                    [r, g, b, a] => [r, g, b, a],
                    _ => return Err("Unsupported APNG color mode.".into()),
                });
                let dst = canvas.get_pixel_mut(x + col as u32, y + row);
                *dst = if ctrl.blend_op == png::BlendOp::Source {
                    src
                } else {
                    over(*dst, src)
                };
            }
        }
        let delay = match (ctrl.delay_num, ctrl.delay_den) {
            (0, _) => Time::new(1, 100),
            (n, 0) => Time::new(n as i64, 100),
            (n, d) => Time::new(n as i64, d as i64),
        };
        append(&canvas, delay, orientation)?;
        if let Some(previous) = previous {
            canvas = previous;
        } else if ctrl.dispose_op == png::DisposeOp::Background {
            for j in y..y + h {
                for i in x..x + w {
                    canvas.put_pixel(i, j, Rgba([0; 4]));
                }
            }
        }
    }
    reader.finish().map_err(err)?;
    Ok(())
}

fn gif_frame(image: DynamicImage, delay: u16) -> gif::Frame<'static> {
    let alpha = image.color().has_alpha();
    let mut rgba = image.into_rgba8();
    let (width, height) = rgba.dimensions();
    for p in rgba.pixels_mut() {
        if p[3] < 32 {
            p.0 = [0; 4];
        } else {
            p[3] = 255;
        }
    }
    let mut frame = gif::Frame::from_rgba_speed(width as u16, height as u16, &mut rgba, 10);
    frame.delay = delay;
    if let Some(key) = frame.transparent {
        // Quantization can merge opaque black into the transparent color.
        let colors = frame.palette.as_ref().unwrap();
        let base = key as usize * 3;
        let alternate = colors
            .as_chunks::<3>()
            .0
            .iter()
            .enumerate()
            .filter(|(i, _)| *i != key as usize)
            .min_by_key(|(_, p)| {
                (0..3)
                    .map(|k| (p[k] as i32 - colors[base + k] as i32).pow(2))
                    .sum::<i32>()
            })
            .map_or(key, |(i, _)| i as u8);
        for (i, p) in frame.buffer.to_mut().iter_mut().zip(rgba.pixels()) {
            if p[3] == 0 {
                *i = key;
            } else if *i == key {
                *i = alternate;
            }
        }
    } else if alpha && let Some(palette) = frame.palette.as_mut().filter(|p| p.len() < 3 * 256) {
        // Some readers use the first frame's transparency to clear later frames.
        frame.transparent = Some((palette.len() / 3) as u8);
        palette.extend_from_slice(&[0; 3]);
    }
    // Even an entirely opaque RGBA frame can be followed by a transparent one.
    frame.dispose = if alpha {
        gif::DisposalMethod::Background
    } else {
        gif::DisposalMethod::Keep
    };
    frame
}

enum Encoder {
    Gif(gif::Encoder<BufWriter<File>>),
    Apng(Box<png::Writer<BufWriter<File>>>),
}

/// Emit a complete stream to the caller's private draft. Commit only after success.
pub fn write(
    path: &Path,
    format: &str,
    plan: &Plan,
    cancel: &AtomicBool,
    mut progress: impl FnMut(usize),
    mut render: impl FnMut(usize) -> Result<DynamicImage, String>,
) -> Result<(), String> {
    check(cancel)?;
    let dir = path
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    let first = plan.frames.first().ok_or("The animation is empty.")?;
    if !matches!(format, "gif" | "apng")
        || (format == "apng" && plan.apng_delays.len() != plan.frames.len())
    {
        return Err("Invalid animation output plan.".into());
    }
    let mut counts = HashMap::<usize, (usize, Option<usize>)>::new();
    for f in &plan.frames {
        check(cancel)?;
        counts.entry(f.index).or_default().0 += 1;
    }
    let mut cache = Cache::default();
    let first_image = render(first.index)?;
    let (w, h, color) = (
        first_image.width(),
        first_image.height(),
        first_image.color(),
    );
    check_size(w, h)?;
    let mut first_image = Some(first_image);
    let writer = BufWriter::new(File::create(path).map_err(err)?);
    let mut encoder = if format == "gif" {
        let mut gif = gif::Encoder::new(writer, w as u16, h as u16, &[]).map_err(err)?;
        gif.set_repeat(gif::Repeat::Infinite).map_err(err)?;
        Encoder::Gif(gif)
    } else {
        let mut png = png::Encoder::new(writer, w, h);
        png.set_color(if color.has_alpha() {
            png::ColorType::Rgba
        } else {
            png::ColorType::Rgb
        });
        png.set_animated(plan.frames.len() as u32, 0).map_err(err)?;
        png.set_compression(png::Compression::Fast);
        Encoder::Apng(Box::new(png.write_header().map_err(err)?))
    };
    for (i, f) in plan.frames.iter().enumerate() {
        check(cancel)?;
        require_space(dir, 5 * u64::from(w) * u64::from(h) + (1 << 20))?;
        let (remaining, stored) = counts.get_mut(&f.index).unwrap();
        *remaining -= 1;
        let frame = if let Some(slot) = *stored {
            cache.get(slot)?
        } else {
            let frame = if let Some(frame) = first_image.take() {
                frame
            } else {
                render(f.index)?
            };
            if (frame.width(), frame.height(), frame.color()) != (w, h, color)
                || !matches!(color, image::ColorType::Rgb8 | image::ColorType::Rgba8)
            {
                return Err("Inconsistent animation canvas or pixel format.".into());
            }
            if *remaining > 0 {
                *stored = Some(cache.store(dir, frame.clone())?);
            }
            frame
        };
        check(cancel)?;
        match &mut encoder {
            Encoder::Gif(gif) => {
                let delay = u16::try_from(ticks(f.end, 100) - ticks(f.start, 100)).map_err(err)?;
                if delay == 0 {
                    return Err("A GIF frame has zero duration.".into());
                }
                gif.write_frame(&gif_frame(frame, delay)).map_err(err)?;
            }
            Encoder::Apng(png) => {
                let (n, d) = plan.apng_delays[i];
                png.set_frame_delay(n, d).map_err(err)?;
                png.write_image_data(frame.as_bytes()).map_err(err)?;
            }
        }
        progress(i + 1);
    }
    check(cancel)?;
    match encoder {
        Encoder::Gif(gif) => gif.into_inner().map_err(err)?.flush().map_err(err)?,
        Encoder::Apng(png) => png.finish().map_err(err)?,
    }
    check(cancel)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    const ROTATE_90: &[u8] = b"II*\0\x08\0\0\0\x01\0\x12\x01\x03\0\x01\0\0\0\x06\0\0\0\0\0\0\0";

    struct Scratch(PathBuf);
    impl Scratch {
        fn create() -> Self {
            static NEXT: AtomicU64 = AtomicU64::new(0);
            let dir = PathBuf::from(".runtime/tmp").join(format!(
                "animation-test-{}-{}",
                std::process::id(),
                NEXT.fetch_add(1, Ordering::Relaxed)
            ));
            fs::create_dir_all(dir.parent().unwrap()).unwrap();
            fs::create_dir(&dir).unwrap();
            Self(dir)
        }
    }
    impl Drop for Scratch {
        fn drop(&mut self) {
            fs::remove_dir_all(&self.0).unwrap();
        }
    }

    fn open(path: &Path, dir: &Path) -> Animation {
        assert!(is_animated(path).unwrap());
        Animation::open(path, Arc::new(AtomicBool::new(false)), dir).unwrap()
    }

    #[test]
    fn gif_disposes_opaque_frames_before_transparent_pixels() {
        let dir = Scratch::create();
        let path = dir.0.join("clear.gif");
        for (width, height, count) in [(4000, 3000, 1), (2, 2, 2)] {
            let mut gif =
                gif::Encoder::new(File::create(&path).unwrap(), width, height, &[]).unwrap();
            for alpha in [255, 0].into_iter().take(count) {
                let image = RgbaImage::from_pixel(2, 2, Rgba([255, 0, 0, alpha]));
                gif.write_frame(&gif_frame(image.into(), 5)).unwrap();
            }
            drop(gif);
            assert_eq!(is_animated(&path).unwrap(), count == 2);
        }
        let mut anim = open(&path, &dir.0);
        assert_eq!(anim.frame(0).unwrap().get_pixel(0, 0).0, [255, 0, 0]);
        assert_eq!(anim.frame(1).unwrap().get_pixel(0, 0).0, [0; 3]);
    }

    #[test]
    fn apng_orients_the_complete_canvas_and_rejects_truncation() {
        let dir = Scratch::create();
        let path = dir.0.join("portrait.png");
        let mut info = png::Info::with_size(2, 1);
        info.exif_metadata = Some(ROTATE_90.into());
        let mut cfg = png::Encoder::with_info(File::create(&path).unwrap(), info).unwrap();
        cfg.set_color(png::ColorType::Rgb);
        cfg.set_animated(2, 0).unwrap();
        let mut png = cfg.write_header().unwrap();
        png.write_image_data(&[1, 2, 3, 4, 5, 6]).unwrap();
        png.set_frame_dimension(1, 1).unwrap();
        png.set_frame_position(1, 0).unwrap();
        png.write_image_data(&[7, 8, 9]).unwrap();
        png.finish().unwrap();
        let mut anim = open(&path, &dir.0);
        assert_eq!((anim.width, anim.height), (1, 2));
        assert_eq!(anim.frame(1).unwrap().as_raw(), &[1, 2, 3, 7, 8, 9]);
        let data = fs::read(&path).unwrap();
        fs::write(&path, &data[..data.len() - 12]).unwrap();
        assert!(Animation::open(&path, Arc::default(), &dir.0).is_err());
        fs::write(&path, &data[..9]).unwrap();
        assert!(is_animated(&path).unwrap_err().contains("PNG header"));
    }

    #[test]
    fn gif_and_apng_round_trip() {
        let dir = Scratch::create();
        let src = Timeline::new(
            [0, 30, 140, 190].map(|n| Time::new(n, 1000)).to_vec(),
            Time::new(26, 100),
        )
        .unwrap();
        for fmt in ["gif", "apng"] {
            let plan = Plan::new(&src, Time::from_integer(0), src.end, None, true, fmt).unwrap();
            let path = dir.0.join(format!("out.{fmt}"));
            let mut draws = Vec::new();
            let mut completed = 0;
            write(
                &path,
                fmt,
                &plan,
                &AtomicBool::new(false),
                |n| completed = n,
                |i| {
                    draws.push(i);
                    let mut image = RgbaImage::from_pixel(8, 2, Rgba([255, 0, 0, 0]));
                    image.put_pixel(i as u32, 0, Rgba([255, 255, 255, 255]));
                    image.put_pixel(4, 0, Rgba([255, 0, 0, 31]));
                    image.put_pixel(5, 0, Rgba([0, 255, 0, 32]));
                    Ok(DynamicImage::ImageRgba8(image))
                },
            )
            .unwrap();
            assert_eq!(completed, 6);
            assert_eq!(draws, [0, 1, 2, 3]);
            let mut anim = open(&path, &dir.0);
            assert_eq!(
                anim.timeline.pts,
                plan.frames.iter().map(|f| f.start).collect::<Vec<_>>()
            );
            assert_eq!(anim.timeline.end, plan.duration());
            for i in [3, 0, 1, 4, 5, 2] {
                let rgb = anim.frame(i).unwrap();
                for x in 0..4 {
                    assert_eq!(
                        rgb.get_pixel(x, 0).0,
                        [if x as usize == plan.frames[i].index {
                            255
                        } else {
                            0
                        }; 3]
                    );
                }
                assert_eq!(
                    rgb.get_pixel(4, 0).0,
                    if fmt == "gif" { [0, 0, 0] } else { [31, 0, 0] }
                );
                assert_eq!(
                    rgb.get_pixel(5, 0).0,
                    if fmt == "gif" {
                        [0, 255, 0]
                    } else {
                        [0, 32, 0]
                    }
                );
            }
            assert!(anim.frame(6).is_err());
        }
    }

    #[test]
    fn apng_poster_partial_blend_and_previous() {
        let dir = Scratch::create();
        let path = dir.0.join("poster.png");
        let mut cfg = png::Encoder::new(File::create(&path).unwrap(), 4, 2);
        cfg.set_color(png::ColorType::Rgba);
        cfg.set_animated(4, 2).unwrap();
        cfg.set_sep_def_img(true).unwrap();
        let mut writer = cfg.write_header().unwrap();
        writer
            .write_image_data(&[255, 0, 255, 255].repeat(8))
            .unwrap();
        use png::{
            BlendOp::{Over, Source},
            DisposeOp::{Background, None, Previous},
        };
        for (x, w, n, d, dispose, blend, color) in [
            (0, 2, 1, 60, None, Over, [200, 0, 0, 128]),
            (0, 2, 1, 30, Previous, Over, [0, 0, 200, 128]),
            (1, 1, 2, 30, Background, Source, [0, 80, 0, 255]),
            (2, 1, 1, 100, None, Source, [200, 200, 0, 255]),
        ] {
            writer.set_frame_dimension(w, 2).unwrap();
            writer.set_frame_position(x, 0).unwrap();
            writer.set_frame_delay(n, d).unwrap();
            writer.set_dispose_op(dispose).unwrap();
            writer.set_blend_op(blend).unwrap();
            writer
                .write_image_data(&color.repeat(2 * w as usize))
                .unwrap();
        }
        writer.finish().unwrap();
        let mut anim = open(&path, &dir.0);
        assert_eq!(anim.timeline.end, Time::new(19, 150));
        let expected = [
            [[100, 0, 0], [100, 0, 0], [0, 0, 0], [0, 0, 0]],
            [[50, 0, 101], [50, 0, 101], [0, 0, 0], [0, 0, 0]],
            [[100, 0, 0], [0, 80, 0], [0, 0, 0], [0, 0, 0]],
            [[100, 0, 0], [0, 0, 0], [200, 200, 0], [0, 0, 0]],
        ];
        for i in [0, 3, 1, 2, 3, 0] {
            let frame = anim.frame(i).unwrap();
            assert_eq!(&frame.as_raw()[..12], expected[i].as_flattened());
        }
    }

    #[test]
    fn animated_webp_and_still_detection() {
        let dir = Scratch::create();
        let path = dir.0.join("input.webp");
        fn chunk(tag: &[u8; 4], data: &[u8]) -> Vec<u8> {
            let mut out = tag.to_vec();
            out.extend((data.len() as u32).to_le_bytes());
            out.extend(data);
            if data.len() % 2 == 1 {
                out.push(0)
            }
            out
        }
        let mut body = b"WEBP".to_vec();
        body.extend(chunk(b"VP8X", &[2, 0, 0, 0, 1, 0, 0, 0, 0, 0]));
        body.extend(chunk(b"ANIM", &[0; 6]));
        for (c, delay) in [(25, 60), (200, 20)] {
            let rgb = RgbImage::from_fn(2, 1, |x, _| image::Rgb([c, x as u8, 0]));
            rgb.save(&path).unwrap();
            assert!(!is_animated(&path).unwrap());
            let mut frame = vec![0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, delay, 0, 0, 2];
            frame.extend(&fs::read(&path).unwrap()[12..]);
            body.extend(chunk(b"ANMF", &frame));
        }
        fs::write(&path, chunk(b"RIFF", &body)).unwrap();
        let mut anim = open(&path, &dir.0);
        assert_eq!(anim.timeline.end, Time::new(8, 100));
        assert_eq!(anim.frame(1).unwrap().get_pixel(0, 0).0, [200, 0, 0]);
        assert_eq!(anim.frame(0).unwrap().get_pixel(0, 0).0, [25, 0, 0]);

        body[12] |= 8;
        let start = body.windows(4).position(|v| v == b"ANMF").unwrap();
        body[start + 8 + 12] = 3;
        body.extend(chunk(
            b"EXIF",
            &[b"Exif\0\0".as_slice(), ROTATE_90].concat(),
        ));
        fs::write(&path, chunk(b"RIFF", &body)).unwrap();
        let mut anim = open(&path, &dir.0);
        assert_eq!((anim.width, anim.height), (1, 2));
        assert_eq!(anim.frame(1).unwrap().get_pixel(0, 1).0, [200, 1, 0]);
        assert_eq!(anim.timeline.pts[1], Time::new(3, 1000));
        assert_eq!(anim.timeline.end, Time::new(23, 1000));
        fs::write(&path, chunk(b"RIFF", &body).split_last().unwrap().1).unwrap();
        assert!(Animation::open(&path, Arc::default(), &dir.0).is_err());
    }

    #[test]
    fn spill_reverse_seek_and_cleanup() {
        let dir = Scratch::create();
        let mut cache = Cache {
            bytes: CACHE_BYTES,
            ..Default::default()
        };
        let frames = [1, 2, 3, 4]
            .map(|c| DynamicImage::ImageRgb8(RgbImage::from_pixel(8, 8, image::Rgb([c, 0, 0]))));
        for frame in &frames {
            cache.store(&dir.0, frame.clone()).unwrap();
        }
        for i in [2, 0, 3, 1] {
            assert_eq!(cache.get(i).unwrap(), frames[i]);
        }
        drop(cache);
        assert_eq!(fs::read_dir(&dir.0).unwrap().count(), 0);
    }

    #[test]
    fn cancellation_keeps_existing_result() {
        let dir = Scratch::create();
        let src = Timeline::new(
            vec![Time::from_integer(0), Time::new(1, 100)],
            Time::new(2, 100),
        )
        .unwrap();
        for format in ["gif", "apng"] {
            let target = dir.0.join(format!("existing.{format}"));
            fs::write(&target, b"previous").unwrap();
            let source = dir.0.join("original.png");
            fs::write(&source, b"source").unwrap();
            let plan =
                Plan::new(&src, Time::from_integer(0), src.end, None, false, format).unwrap();
            let cancel = AtomicBool::new(false);
            let result = crate::platform::write_output(&source, &target, |tmp| {
                write(
                    tmp,
                    format,
                    &plan,
                    &cancel,
                    |_| cancel.store(true, Ordering::Relaxed),
                    |_| Ok(DynamicImage::new_rgb8(8, 8)),
                )
            });
            assert!(result.unwrap_err().contains("Cancelled"));
            assert_eq!(fs::read(&target).unwrap(), b"previous");
        }
    }
}
