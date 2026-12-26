// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

use ashenmere_ascii::{media, platform, project::Input, source::Source, still};
use std::{
    fs,
    path::Path,
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
};

const MOVIE: &str = "tests/fixtures/rotated-vfr.mp4";
const PHOTO: &str = "tests/fixtures/pattern.png";

#[test]
fn legacy_and_exact_project() {
    let v2 = Input::open(Path::new("tests/fixtures/project-v2.json")).unwrap();
    assert!(v2.canvas == "Auto (sharp)" && v2.format == "TXT" && v2.path.ends_with("pattern.png"));
    assert_eq!(v2.settings.fps, Some(30000. / 1001.));
    let legacy = Input::open(Path::new("tests/fixtures/project-legacy.json")).unwrap();
    assert!(legacy.canvas == "Custom" && legacy.format == "PNG");
    assert_eq!((legacy.settings.width, legacy.settings.height), (320, 180));
    let mut s = legacy.settings;
    s.columns = 200;
    still::auto_size(&mut s, &still::decode(Path::new(PHOTO)).unwrap()).unwrap();
    assert_eq!((s.width, s.height), (2000, 1124));
}

#[test]
fn refuse_future_schema_and_escaping_hint() {
    let file = std::env::temp_dir().join(format!("ash-test-{}.json", std::process::id()));
    for body in [
        r#"{"version":99,"source":"pattern.png","settings":{}}"#,
        r#"{"version":2,"source":"pattern.png","portable_source":"C:/bad.png","settings":{}}"#,
    ] {
        fs::write(&file, body).unwrap();
        assert!(Input::open(&file).is_err());
        assert_eq!(fs::read_to_string(&file).unwrap(), body);
    }
    fs::remove_file(file).unwrap();
}

#[test]
fn display_matrix_applied_before_render() {
    let first = media::first_frame(Path::new(MOVIE), Arc::default()).unwrap();
    let expected = image::open("tests/fixtures/frame-90.png")
        .unwrap()
        .into_rgb8();
    assert_eq!(first.dimensions(), (90, 160));
    assert!(
        first == expected,
        "Rotated RGB differs from the independent decoder"
    );
}

#[test]
fn cancelled_export_preserves_target_and_closes_files() {
    let dir = std::env::temp_dir().join(format!("ash-{}-юникод", std::process::id()));
    fs::create_dir(&dir).unwrap();
    let path = dir.join("old result.mp4");
    fs::write(&path, b"previous").unwrap();
    let cancel = Arc::new(AtomicBool::new(false));
    let mut calls = 0;
    let mut source = Source::open(Path::new(MOVIE), cancel.clone(), None).unwrap();
    let mut settings = source.info.input.settings.clone();
    (settings.width, settings.height, settings.columns) = (90, 160, 20);
    let err = source
        .export(
            &path,
            &settings,
            source.info.full,
            "mp4",
            None,
            |count, _| {
                calls = count;
                if count == 4 {
                    cancel.store(true, Ordering::Relaxed);
                }
            },
        )
        .unwrap_err();
    assert_eq!(err, "Cancelled");
    assert_eq!(calls, 4);
    assert_eq!(fs::read(&path).unwrap(), b"previous");
    assert_eq!(fs::read_dir(&dir).unwrap().count(), 1);
    let alias = dir.join("alias.mp4");
    fs::hard_link(&path, &alias).unwrap();
    assert!(platform::write_output(&path, &alias, |_| Ok(())).is_err());
    fs::remove_file(alias).unwrap();
    fs::remove_file(path).unwrap();
    fs::remove_dir(dir).unwrap();
}
