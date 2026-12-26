// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

use super::*;
use sha2::{Digest, Sha256};
use std::fmt::Write;

#[test]
fn sharp_geometry_and_validation() {
    for (w, h, cols, size) in [
        (96, 64, 200, (2000, 1333)),
        (52, 96, 200, (2000, 3692)),
        (1920, 1080, 150, (1920, 1080)),
        (3840, 2160, 200, (3840, 2160)),
    ] {
        assert_eq!(sharp_size(w, h, cols, 0.7), size);
    }
    let (width, height) = sharp_size(1000, 1172, 400, 1.);
    let mut s = Settings {
        width,
        height,
        columns: 400,
        font_ratio: 1.,
        ..Default::default()
    };
    s.validate().unwrap();
    assert!((width as f64 * 1172. / (height as f64 * 1000.) - 1.).abs() <= 0.0025);
    s.crop = "0,0,NaN,1".into();
    assert!(s.validate().is_err());
    s.crop.clear();
    s.columns = 0;
    assert!(s.validate().is_err());
    s.columns = 20;
    s.background = "#00ee👍".into();
    assert!(s.validate().is_err());
}

#[test]
fn small_frames_and_transparency() {
    let rgb = RgbImage::from_pixel(1, 1, image::Rgb([39, 157, 222]));
    let s = Settings {
        width: 7,
        height: 7,
        columns: 20,
        ..Default::default()
    };
    let samples = resample::sample(&rgb, &s, [0., 0., 1., 1.], 14).unwrap();
    assert!(
        samples
            .iter()
            .all(|(p, visible)| *visible && *p == [39., 157., 222.].map(|v| v / 255.))
    );
    assert!(resample::sample(&RgbImage::new(0, 0), &s, [0., 0., 1., 1.], 14).is_err());
    let rgba = resample::rgba(vec![255, 255, 255, 255, 0, 0, 0, 0], (2, 1), (1, 1));
    assert_eq!(rgba, [255, 255, 255, 128]);
}

fn hash(data: &[u8]) -> String {
    let mut hex = String::with_capacity(64);
    for byte in Sha256::digest(data) {
        write!(hex, "{byte:02x}").unwrap();
    }
    hex
}

#[test]
fn freetype_with_a_redistributable_font() {
    let s = Settings {
        width: 200,
        height: 100,
        columns: 20,
        ..Default::default()
    };
    let renderer = Renderer::new(&s, Path::new("assets/Inter.ttf")).unwrap();
    let frame = RgbImage::from_fn(160, 80, |x, _| {
        image::Rgb([if x < 80 { 0 } else { 255 }; 3])
    });
    let out = renderer.render(&frame).unwrap();
    assert!(
        out.text
            .lines()
            .all(|row| row.starts_with("          ") && !row.trim().is_empty())
    );
    assert!(out.image.as_bytes().iter().any(|&v| v > 0));
    assert_eq!(renderer.render(&frame).unwrap().image, out.image);
}

fn synthetic(phase: u32) -> RgbImage {
    RgbImage::from_fn(201, 113, |x, y| {
        let x = (x + phase) % 201;
        image::Rgb([
            (x * 3 + y * 5) as u8,
            ((x ^ y) * 7) as u8,
            (x as i32 * 11 - y as i32 * 13) as u8,
        ])
    })
}

#[test]
#[cfg_attr(not(windows), ignore = "Requires the reference Windows Consolas font")]
fn synthetic_render_hashes() {
    let evidence: serde_json::Value =
        serde_json::from_str(include_str!("../../tests/fixtures/observations.json")).unwrap();
    let input = synthetic(0);
    assert_eq!(hash(input.as_raw()), evidence["synthetic_rgb_sha256"]);
    let font = std::env::var_os("WINDIR").map(|dir| Path::new(&dir).join("Fonts/consola.ttf"));
    let Some(font) = font
        .filter(|path| std::fs::read(path).is_ok_and(|bytes| hash(&bytes) == evidence["font"][1]))
    else {
        eprintln!("Skipping render hashes. Consolas is missing or its SHA-256 differs.");
        return;
    };
    let cases = evidence["renders"].as_object().unwrap();
    assert_eq!(cases.len(), 5);
    for (label, case) in cases {
        let s: Settings = serde_json::from_value(case["settings"].clone()).unwrap();
        let renderer = Renderer::new(&s, &font).unwrap();
        let cells = renderer.cells(&input).unwrap();
        let out = renderer.render(&input).unwrap();
        assert_eq!(
            [out.rows, out.cols],
            serde_json::from_value::<[u32; 2]>(case["grid_shape"].clone()).unwrap()
        );
        assert_eq!([out.image.width(), out.image.height()], [s.width, s.height]);
        assert_eq!(out.image.color().has_alpha(), s.transparent);
        assert!(
            out.text
                .lines()
                .all(|line| line.chars().count() == s.columns as usize)
        );
        assert_eq!(out.text.lines().count(), out.rows as usize);
        let ids: Vec<u8> = cells
            .iter()
            .flat_map(|c| (c.id as i32).to_le_bytes())
            .collect();
        let inks: Vec<u8> = cells.iter().flat_map(|c| c.ink).collect();
        let active: Vec<u8> = cells.iter().map(|c| u8::from(c.active)).collect();
        let checks = [
            ("masks", hash(&renderer.masks)),
            ("ids", hash(&ids)),
            ("ink", hash(&inks)),
            ("active", hash(&active)),
            ("text", hash(out.text.as_bytes())),
            ("pixels", hash(out.image.as_bytes())),
        ];
        for (stage, sha) in checks {
            let matched = sha == case["sha256"][stage];
            println!("render {label} {stage} {matched} {sha}");
            assert_eq!(sha, case["sha256"][stage], "{label} {stage}");
        }
        let count = active.iter().filter(|&&b| b != 0).count();
        assert_eq!(count, case["active_count"], "{label} active count");
    }
}

#[test]
#[ignore = "CPU benchmark using the Windows Consolas font."]
fn benchmark_cpu() {
    benchmark(false);
}

#[test]
#[ignore = "Requires a physical Direct3D 11 adapter. A CPU fallback fails this test."]
fn benchmark_d3d11() {
    benchmark(true);
}

fn benchmark(accelerated: bool) {
    use std::time::Instant;
    let mut device = Graphics::default();
    let font = Path::new(&std::env::var_os("WINDIR").unwrap()).join("Fonts/consola.ttf");
    let font_sha256 = hash(&std::fs::read(&font).unwrap());
    let frames: Vec<_> = (0..12).map(synthetic).collect();
    let input_sha256 = hash(frames[0].as_raw());
    for (width, height) in [(1280, 720), (1920, 1080), (3840, 2160)] {
        for mode in ["black", "color", "alpha"] {
            let s = Settings {
                width,
                height,
                background: if mode == "color" {
                    "#a23c7f"
                } else {
                    "#000000"
                }
                .into(),
                transparent: mode == "alpha",
                ..Default::default()
            };
            let clock = Instant::now();
            let renderer = Renderer::new(&s, &font).unwrap();
            let mut draw = |input: &RgbImage| {
                let frame = renderer
                    .compose(input, false, true, accelerated.then_some(&mut device))
                    .unwrap();
                if accelerated {
                    assert_eq!(frame.backend, "Direct3D 11", "{:?}", device.failure());
                }
                frame
            };
            let cold = draw(&frames[0]);
            let cold_ms = clock.elapsed().as_secs_f64() * 1000.;
            let mut warm_ms = Vec::new();
            let mut pixels = Vec::new();
            let mut texts = Vec::new();
            for frame in &frames {
                let clock = Instant::now();
                let out = draw(frame);
                warm_ms.push(clock.elapsed().as_secs_f64() * 1000.);
                pixels.push(hash(out.image.as_bytes()));
                texts.push(hash(out.text.as_bytes()));
            }
            assert_eq!(pixels[0], hash(cold.image.as_bytes()));
            assert_eq!(texts[0], hash(cold.text.as_bytes()));
            let mut sorted = warm_ms.clone();
            sorted.sort_by(f64::total_cmp);
            println!(
                "\n{}",
                serde_json::json!({
                    "engine":if accelerated{"d3d11"}else{"rust"},"width":width,"height":height,"mode":mode,
                    "font_sha256":font_sha256,"frame0_sha256":input_sha256,
                    "cold_ms":cold_ms,"warm_ms":warm_ms,"median_ms":(sorted[5]+sorted[6])/2.,
                    "pixels_sha256":pixels,"text_sha256":texts,
                })
            );
        }
    }
}

#[test]
fn unchanged_metrics_reuse_the_atlas_and_match_a_fresh_renderer() {
    let font = Path::new("assets/Inter.ttf");
    let mut s = Settings {
        width: 333,
        height: 190,
        columns: 35,
        ramp: "Classic".into(),
        ..Default::default()
    };
    let mut r = Renderer::new(&s, font).unwrap();
    let input = synthetic(2);
    let ptr = r.masks.as_ptr();
    for i in 0..5 {
        s.brightness = i as f32 * 0.05;
        s.contrast = 1.2;
        s.gamma = 1. + i as f32 * 0.1;
        s.background = "#003040".into();
        s.color = "Gradient".into();
        s.transparent = i == 2;
        r.update(&s, font).unwrap();
        assert_eq!(r.masks.as_ptr(), ptr);
        let fresh = Renderer::new(&s, font).unwrap().render(&input).unwrap();
        let same = r.render(&input).unwrap();
        assert!(fresh.image == same.image);
        assert_eq!(fresh.text, same.text);
    }
    let mut gpu = Graphics::default();
    gpu.reject("Unavailable".into());
    let out = r.compose(&input, false, true, Some(&mut gpu)).unwrap();
    assert_eq!(out.backend, "CPU");
    assert!(r.render(&input).unwrap().image == out.image);
}

#[test]
#[ignore = "Runs the physical GPU matrix and simulated device loss"]
fn graphics_matrix() {
    let font = crate::platform::font().unwrap();
    let mut gpu = Graphics::default();
    let mut count = 0;
    for (width, height) in [(321, 181), (1279, 719), (1920, 1080), (3840, 2160)] {
        for (i, preset) in [
            "Detailed",
            "Classic",
            "Blocks",
            "Binary",
            "Fine lines",
            "Minimal",
            "Dense",
            "Dots",
            "Classic",
        ]
        .iter()
        .enumerate()
        {
            let s = Settings {
                width,
                height,
                columns: if i == 0 { 200 } else { 97 + i as u32 * 7 },
                ramp: preset.to_string(),
                custom: if i == 8 {
                    " .:,oO#@".into()
                } else {
                    String::new()
                },
                gamma: 0.65 + 0.1 * i as f32,
                luminance: (i * 4) as u8,
                color: ["Original", "White", "Gradient"][i % 3].into(),
                crop: if i % 3 == 1 {
                    "0.15,0.18,0.8,0.85".into()
                } else {
                    String::new()
                },
                fit: if i % 2 == 1 {
                    "Cover".into()
                } else {
                    "Contain".into()
                },
                transparent: i % 2 == 1 || i == 8,
                background: if i % 3 == 0 {
                    "#29124f".into()
                } else {
                    "#000000".into()
                },
                ..Default::default()
            };
            let renderer = Renderer::new(&s, &font).unwrap();
            for n in 0..4 {
                let input = synthetic(i as u32 + n);
                let cpu = renderer.compose(&input, n % 2 == 0, true, None).unwrap();
                let accelerated = renderer
                    .compose(&input, n % 2 == 0, true, Some(&mut gpu))
                    .unwrap();
                assert_eq!(accelerated.backend, "Direct3D 11", "{:?}", gpu.failure());
                assert_eq!(cpu.text, accelerated.text);
                assert!(
                    cpu.image == accelerated.image,
                    "{width}x{height} {preset} {n}"
                );
                count += 1;
            }
        }
    }
    assert_eq!(count, 144);
    println!("GPU matrix: {count} exact CPU/GPU pixel and text pairs");
    let renderer = Renderer::new(&Settings::default(), &font).unwrap();
    let frame = synthetic(0);
    let baseline = renderer.render(&frame).unwrap();
    gpu.lose_next = true;
    for _ in 0..2 {
        let after = renderer
            .compose(&frame, false, true, Some(&mut gpu))
            .unwrap();
        assert_eq!(after.backend, "CPU");
        assert!(after.image == baseline.image);
        assert_eq!(after.text, baseline.text);
    }
    assert_eq!(gpu.failure(), Some("Simulated device loss"));
}
