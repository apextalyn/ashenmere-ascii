// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

use super::*;
use std::{fs, thread, time::Duration};

fn settle(app: &mut App) {
    let start = Instant::now();
    while app.active() {
        assert!(start.elapsed() < Duration::from_secs(12), "{}", app.status);
        app.tick();
        thread::sleep(Duration::from_millis(2));
    }
}

fn temp(ext: &str) -> PathBuf {
    std::env::temp_dir().join(format!("app-test-{}.{ext}", std::process::id()))
}

#[test]
fn latest_edit_compare_and_text_match_the_visible_revision() {
    let mut app = App::new(Some(Path::new("tests/fixtures/pattern.png")), || {});
    settle(&mut app);
    assert!(app.can_copy && app.valid);
    let initial = app.preview.clone();
    assert_eq!(initial.dimensions(), (1200, 674));
    let fit_text = app.text.clone();
    app.update(Action::Edit("zoom", "100%".into()));
    settle(&mut app);
    assert_eq!(app.preview.dimensions(), (2000, 1124));
    assert_eq!(app.text, fit_text);
    app.update(Action::Edit("zoom", "Fit".into()));
    settle(&mut app);
    assert_eq!(app.preview, initial);
    app.update(Action::Mode(2));
    settle(&mut app);
    assert_ne!(app.preview, initial);
    app.update(Action::Mode(1));
    for n in 40..78 {
        app.update(Action::Edit("columns", n.to_string()))
    }
    assert!(!app.can_copy && !app.valid);
    settle(&mut app);
    assert_eq!(app.settings.columns, 77);
    assert_eq!(app.text.lines().next().unwrap().chars().count(), 77);
    assert!(!app.text.contains('\r'));
    assert!(!app.crop_image.is_empty());
    let last = app.preview.clone();
    app.update(Action::Edit("columns", "1".into()));
    assert_eq!(app.settings.columns, 77);
    assert!(app.status.contains("columns"));
    app.update(Action::Drop("tests/fixtures/missing.mp4".into()));
    settle(&mut app);
    assert_eq!(app.preview, last);
    app.update(Action::Edit("format", "TXT".into()));
    settle(&mut app);
    let path = temp("txt");
    app.start_save(false, path.clone());
    settle(&mut app);
    assert_eq!(
        fs::read_to_string(&path).unwrap(),
        app.text.replace('\n', "\r\n")
    );
    fs::remove_file(path).unwrap();
    app.update(Action::Crop([0.1, 0., 0.9, 0.5]));
    settle(&mut app);
    assert!(app.settings.height < 435);
    app.update(Action::Reset);
    settle(&mut app);
    assert_eq!(app.preview, initial);
    assert_eq!(app.canvas, "Auto (sharp)");
}

#[test]
fn video_clock_hidden_fields_and_cancelled_export() {
    let mut app = App::new(Some(Path::new("tests/fixtures/rotated-vfr.mp4")), || {});
    settle(&mut app);
    assert!(app.has_audio && app.valid && !app.monitor);
    assert!(app.summary.contains("50 frames"));
    app.update(Action::Edit("columns", "32".into()));
    app.update(Action::Edit("fps", "0".into()));
    assert_eq!(app.fps, "Source");
    app.update(Action::Edit("format", "PNG".into()));
    app.update(Action::Seek(1.3));
    settle(&mut app);
    assert!(app.valid && app.index > 0);
    let index = app.index;
    let text = app.text.clone();
    app.update(Action::Edit("format", "TXT".into()));
    settle(&mut app);
    assert_eq!(app.index, index);
    assert_eq!(app.text, text);
    app.update(Action::Edit("seconds", "1".into()));
    app.update(Action::Edit("fps", "24".into()));
    app.update(Action::Edit("loop", "Ping-pong".into()));
    settle(&mut app);
    assert!(app.summary.contains("46 frames"));
    app.update(Action::FullSource);
    app.update(Action::Edit("format", "MP4".into()));
    settle(&mut app);
    assert!(app.summary.contains("50 frames"));
    assert_eq!(app.settings.r#loop, "Repeat");
    let file = temp("mp4");
    fs::write(&file, b"prior output").unwrap();
    app.start_save(false, file.clone());
    app.update(Action::Drop("tests/fixtures/pattern.png".into()));
    assert!(app.busy && !app.opening);
    app.update(Action::Cancel);
    settle(&mut app);
    assert!(app.status.contains("Cancel"));
    assert_eq!(fs::read(&file).unwrap(), b"prior output");
    fs::remove_file(file).unwrap();
    app.update(Action::Seek(0.7));
    settle(&mut app);
    assert!(app.valid && app.index > 0);
    app.update(Action::Restart);
    settle(&mut app);
    assert_eq!(app.index, 0);
}

#[test]
fn bad_project_keeps_the_current_session_and_device_choices() {
    let mut app = App::new(Some(Path::new("tests/fixtures/pattern.png")), || {});
    settle(&mut app);
    app.update(Action::Edit("renderer", "2".into()));
    settle(&mut app);
    let revision = app.revision;
    app.update(Action::Edit("encoder", "1".into()));
    assert_eq!(app.acceleration.renderer, Device::Gpu);
    assert_eq!(app.acceleration.encoder, Device::Cpu);
    assert!(app.valid && !app.active());
    let file = temp("json");
    let video = std::path::absolute("tests/fixtures/rotated-vfr.mp4").unwrap();
    let data = serde_json::json!({"source":video, "settings":{"start":99}});
    fs::write(&file, data.to_string()).unwrap();
    app.update(Action::Drop(file.clone()));
    settle(&mut app);
    assert!(
        app.status.contains("Start must be before"),
        "{}",
        app.status
    );
    assert!(app.valid && app.can_copy);
    assert_eq!(app.revision, revision);
    assert_eq!(app.name, "pattern.png");
    app.update(Action::Drop(video));
    settle(&mut app);
    assert!(app.valid && app.animated && app.revision > revision);
    assert_eq!(app.acceleration.renderer, Device::Gpu);
    assert_eq!(app.acceleration.encoder, Device::Cpu);
    fs::remove_file(file).unwrap();
}

#[test]
fn tall_source_can_be_repaired_from_crop() {
    let file = temp("png");
    image::RgbImage::new(100, 1000).save(&file).unwrap();
    let mut app = App::new(Some(&file), || {});
    settle(&mut app);
    assert!(
        !app.valid && app.status.contains("163 columns"),
        "{}",
        app.status
    );
    assert!(!app.crop_image.is_empty());
    app.update(Action::Crop([0., 0., 1., 0.4]));
    settle(&mut app);
    assert!(app.valid);
    assert_eq!((app.settings.width, app.settings.height), (1024, 4096));
    app.shutdown();
    fs::remove_file(file).unwrap();
}
