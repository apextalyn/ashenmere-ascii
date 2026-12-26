// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

use ashenmere_ascii::{
    platform,
    project::{Input, Timing},
    render::Settings,
    source::Source,
    still,
    timing::Time,
};
use serde_json::{Value, json};
use std::{
    fs,
    path::{Path, PathBuf},
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
};

fn folder(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("Ashenmere {name} {} – Δ", std::process::id()));
    fs::create_dir(&dir).unwrap();
    dir
}

#[test]
fn portable_json_v2_preserves_unknown_values_and_legacy_numbers() {
    let dir = folder("round trip");
    let file = dir.join("session.json");
    let image = dir.join("photo.png");
    fs::copy("tests/fixtures/pattern.png", &image).unwrap();
    fs::write(
        &file,
        json!({
            "version":2,"settings":{"invert":1,"columns":30.0,"fps":29.97,"future_setting":[2,1]},
            "source":"unavailable.png","portable_source":"photo.png",
            "timing_exact":{"fps":"30000/1001","seconds":"1/3","start":"2/7","other":"old"},
            "future":{"token":"retained"},"canvas":"Auto (sharp)","export_format":"TXT"
        })
        .to_string(),
    )
    .unwrap();
    let input = Input::open(&file).unwrap();
    assert!(input.settings.invert);
    assert_eq!(
        input.timing,
        Timing::fields("30000/1001", "2/7", "1/3").unwrap()
    );
    assert_eq!(input.settings.columns, 30);
    let mut s = input.settings.clone();
    s.brightness = 0.25;
    let cancel = AtomicBool::new(false);
    input
        .save(
            &file,
            &s,
            input.timing,
            (&input.canvas, "TXT"),
            Time::new(24, 1),
            &cancel,
        )
        .unwrap();
    let data: Value = serde_json::from_slice(&fs::read(&file).unwrap()).unwrap();
    assert_eq!(data["settings"]["future_setting"], json!([2, 1]));
    assert_eq!(data["timing_exact"]["other"], "old");
    assert_eq!(data["timing_exact"]["fps"], "30000/1001");
    assert_eq!(data["future"]["token"], "retained");
    assert_eq!(data["settings"]["brightness"], 0.25);
    assert_eq!(data["portable_source"], "photo.png");
    assert_eq!(data["canvas"], "Auto (sharp)");
    let moved = dir.with_extension("moved");
    fs::rename(&dir, &moved).unwrap();
    let project = moved.join("session.json");
    let reopened = Input::open(&project).unwrap();
    assert!(same_file::is_same_file(moved.join("photo.png"), &reopened.path).unwrap());
    let t = Timing::fields("Source", "0", "2").unwrap();
    reopened
        .save(
            &project,
            &s,
            t,
            (&input.canvas, "PNG"),
            Time::new(30000, 1001),
            &cancel,
        )
        .unwrap();
    assert_eq!(Input::open(&project).unwrap().timing, t);
    let save = || {
        reopened.save(
            &project,
            &s,
            t,
            (&input.canvas, "TXT"),
            Time::new(24, 1),
            &cancel,
        )
    };
    let previous = fs::read(&project).unwrap();
    cancel.store(true, Ordering::Release);
    assert_eq!(save().unwrap_err(), "Cancelled");
    assert_eq!(fs::read(&project).unwrap(), previous);
    cancel.store(false, Ordering::Release);
    for existing in [
        r#"{"version":99,"settings":{},"source":"photo.png"}"#,
        r#"{"settings":{"theme":"dark"}}"#,
        r#"{"settings":{"columns":1},"source":"photo.png"}"#,
        r#"{"settings":{},"source":"photo.png","timing_exact":{"seconds":"bad"}}"#,
    ] {
        fs::write(&project, existing).unwrap();
        assert!(save().is_err());
        assert_eq!(fs::read_to_string(&project).unwrap(), existing);
    }
    fs::remove_file(project).unwrap();
    fs::remove_file(moved.join("photo.png")).unwrap();
    fs::remove_dir(moved).unwrap();
}

#[test]
fn stable_source_and_atomic_failures() {
    let dir = folder("transaction");
    let input = dir.join("input.png");
    let target = dir.join("prior.png");
    fs::copy("tests/fixtures/pattern.png", &input).unwrap();
    fs::write(&target, b"previous").unwrap();
    let src = Source::open(&input, Arc::default(), None).unwrap();
    let alias = dir.join("alias.png");
    fs::hard_link(&input, &alias).unwrap();
    assert!(fs::write(&input, b"new pixels").is_err());
    assert!(fs::write(&alias, b"replace via alias").is_err());
    assert!(fs::rename(&target, &input).is_err());
    assert!(platform::require_space(&dir, u64::MAX).is_err());
    let result = platform::write_output(&input, &target, |draft| {
        fs::write(draft, b"partial").unwrap();
        Err::<(), _>("Simulated write error".into())
    });
    assert!(result.is_err());
    assert_eq!(fs::read(&target).unwrap(), b"previous");
    assert_eq!(fs::read_dir(&dir).unwrap().count(), 3);
    let late = dir.join("late.png");
    for destination in [&target, &late] {
        let cancel = AtomicBool::new(false);
        let result = platform::write_cancellable(&input, destination, &cancel, |draft| {
            fs::write(draft, b"complete but cancelled").unwrap();
            cancel.store(true, Ordering::Release);
            Ok(())
        });
        assert_eq!(result.unwrap_err(), "Cancelled");
        assert_eq!(fs::read(&target).unwrap(), b"previous");
        assert!(!late.exists());
        assert_eq!(fs::read_dir(&dir).unwrap().count(), 3);
    }
    let result = platform::write_output(&input, &late, |draft| {
        fs::write(draft, b"new output").unwrap();
        fs::write(&late, b"another writer").unwrap();
        Ok(())
    });
    assert!(result.is_err());
    assert_eq!(fs::read(&late).unwrap(), b"another writer");
    fs::remove_file(late).unwrap();
    drop(src);
    fs::write(&input, b"broken").unwrap();
    assert!(Source::open(&input, Arc::default(), None).is_err());
    for name in [input, target, alias] {
        fs::remove_file(name).unwrap();
    }
    fs::remove_dir(dir).unwrap();
}

#[test]
fn extremes_and_crop_match_original_canvas() {
    for (w, h, columns, ratio) in [
        (300, 500, 200, 0.7),
        (4096, 80, 400, 1.),
        (1, 1, 20, 0.35),
        (4096, 1, 300, 0.7),
        (100, 1000, 160, 0.7),
        (100, 1000, 200, 0.4),
    ] {
        let mut s = Settings {
            columns,
            font_ratio: ratio,
            ..Default::default()
        };
        still::canvas(&mut s, "Auto (sharp)", (w, h)).unwrap();
        s.validate().unwrap();
        assert!((s.width * h).abs_diff(s.height * w) <= w.max(h));
    }
    let mut s = Settings {
        crop: "0,0,1,0.4".into(),
        ..Default::default()
    };
    still::canvas(&mut s, "Auto (sharp)", (100, 1000)).unwrap();
    assert_eq!((s.width, s.height), (1024, 4096));
    let mut s = Settings {
        columns: 400,
        font_ratio: 0.35,
        ..Default::default()
    };
    still::canvas(&mut s, "Auto (sharp)", (2050, 4096)).unwrap();
    assert_eq!((s.width, s.height), (1822, 3640));
}

#[test]
fn invalid_clock_cannot_drive_allocation() {
    for t in [
        "1/0",
        "-1",
        "1/1000000001",
        "NaN",
        "Inf",
        "9999999999999999999999999",
    ] {
        assert!(Timing::fields("Source", t, "1").is_err());
    }
    assert!(Timing::fields("0", "0", "1").is_err());
    assert!(Timing::fields("1", "0", "3601").is_err());
    assert!(Input::open(Path::new("//host/remote.mp4")).is_err());
}
