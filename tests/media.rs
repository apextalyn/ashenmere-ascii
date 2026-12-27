// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later
use ashenmere_ascii::{
    media::{AudioSource, Encoder, VideoError, VideoReader, VideoWriter},
    platform::write_output,
    timing::{Plan, Time, Timeline, ticks},
};
use std::{
    fs,
    path::{Path, PathBuf},
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
};

const MOVIE: &str = "tests/fixtures/rotated-vfr.mp4";

fn output(name: &str) -> PathBuf {
    std::env::temp_dir().join(format!("ashen-{}-{name}.mp4", std::process::id()))
}

#[test]
fn exact_vfr_index_b_frame_seeks_and_cancel_reset() {
    let flag = Arc::new(AtomicBool::new(false));
    let mut reader = VideoReader::open(Path::new(MOVIE), flag.clone()).unwrap();
    assert_eq!((reader.width, reader.height), (90, 160));
    assert!(reader.has_audio);
    assert_eq!(reader.pts.len(), 50);
    let (n, d) = reader.time_base;
    assert_eq!(reader.end * n * 15, 44 * d);
    for (&pts, tick) in reader.pts.iter().zip((0..30).chain((30..90).step_by(3))) {
        assert_eq!(pts * n * 30, tick * d);
    }
    let frames: Vec<_> = (0..50).map(|i| reader.frame(i).unwrap()).collect();
    for i in [3, 49, 0, 39, 4, 4, 11] {
        assert!(reader.frame(i).unwrap() == frames[i]);
    }
    flag.store(true, Ordering::Relaxed);
    assert_eq!(reader.frame(2).unwrap_err(), "Cancelled");
    flag.store(false, Ordering::Relaxed);
    assert!(reader.frame(2).unwrap() == frames[2]);
    assert!(reader.frame(50).is_err());
}

#[test]
fn irregular_output_accepts_stills_with_or_without_trimmed_audio() {
    let source = Path::new(MOVIE);
    for audio in [false, true] {
        let path = output(if audio { "aac" } else { "silent" });
        let flag = Arc::new(AtomicBool::new(false));
        write_output(source, &path, |draft| {
            let sound = audio.then_some(AudioSource {
                path: source,
                start: (1, 3),
            });
            let mut writer = VideoWriter::create(draft, (81, 45), 30000, sound, flag.clone())?;
            let frame = image::RgbImage::new(81, 45);
            assert!(writer.write(&frame, 1, 1).is_err());
            assert!(writer.write(&frame, 0, i64::from(i32::MAX)).is_err());
            writer.write(&frame, 0, 1001)?;
            writer.write(&frame, 1001, 7000)?;
            writer.write(&frame, 8001, 3000)?;
            writer.finish().map_err(Into::into)
        })
        .unwrap();
        let reader = VideoReader::open(&path, flag).unwrap();
        assert_eq!((reader.width, reader.height), (82, 46));
        assert_eq!(reader.has_audio, audio);
        assert_eq!(reader.time_base, (1, 30000));
        assert_eq!(reader.pts, [0, 1001, 8001]);
        assert_eq!(reader.end, 11001);
        drop(reader);
        fs::remove_file(path).unwrap();
    }
}

#[test]
fn long_mp4_holds_survive_precise_trims() {
    let path = output("long-holds");
    let pts = [0, 3000, 3430].map(|ms| Time::new(ms, 1000));
    let source = Timeline::new(pts.to_vec(), Time::new(5430, 1000)).unwrap();
    // At nanosecond precision the first hold is INT_MAX ticks or longer.
    for trim in [852_516_353, 123_456_789] {
        let start = Time::new(trim, 1_000_000_000);
        let plan = Plan::new(&source, start, source.end, None, false, "mp4").unwrap();
        let scale = plan.timescale();
        write_output(Path::new(MOVIE), &path, |draft| {
            let mut writer = VideoWriter::create(draft, (80, 48), scale, None, Arc::default())?;
            let image = image::RgbImage::new(80, 48);
            for frame in &plan.frames {
                let pts = ticks(frame.start, scale);
                writer.write(&image, pts, ticks(frame.end, scale) - pts)?;
            }
            writer.finish().map_err(Into::into)
        })
        .unwrap();
        let reader = VideoReader::open(&path, Arc::default()).unwrap();
        assert_eq!(reader.pts.len(), 3);
        assert_eq!(reader.time_base, (1, i64::from(scale)));
        assert_eq!(reader.pts[1], ticks(source.pts[1] - start, scale));
        assert_eq!(reader.pts[2], ticks(source.pts[2] - start, scale));
        let duration = Time::new(reader.end, reader.time_base.1);
        assert!(ticks(duration, 1_000_000_000).abs_diff(5_430_000_000 - trim) <= 1);
    }
    fs::remove_file(path).unwrap();
}

#[test]
fn near_cfr_mp4_preserves_each_native_tick_and_rejects_a_short_tail() {
    let path = output("native-ticks");
    let frame = image::RgbImage::new(80, 48);
    write_output(Path::new(MOVIE), &path, |draft| {
        let mut writer = VideoWriter::create(draft, (80, 48), 1000, None, Arc::default())?;
        for (start, duration) in [(0, 33), (33, 34), (67, 33), (100, 33)] {
            writer.write(&frame, start, duration)?;
        }
        writer.finish().map_err(Into::into)
    })
    .unwrap();
    let mut reader = VideoReader::open(&path, Arc::default()).unwrap();
    assert_eq!(reader.time_base, (1, 1000));
    assert_eq!(reader.pts, [0, 33, 67, 100]);
    assert_eq!(reader.end, 133);
    for i in [3, 1, 0, 2] {
        assert_eq!(reader.frame(i).unwrap().dimensions(), (80, 48));
    }
    drop(reader);
    let mut bytes = fs::read(&path).unwrap();
    bytes.pop();
    fs::write(&path, bytes).unwrap();
    let error = VideoReader::open(&path, Arc::default()).err().unwrap();
    assert!(error.contains("Incomplete media file"), "{error}");
    fs::remove_file(path).unwrap();
}

#[test]
fn corrupt_picture_or_passthrough_aac_rolls_back_an_export() {
    // Payloads of packets 24 (zero-based) in the checked-in fixture. Keep the
    // MP4 index and H.264 length prefix intact so import and the first frames succeed.
    for (name, payload) in [("avc", 40151..41100), ("aac", 27506..28018)] {
        let mut data = fs::read(MOVIE).unwrap();
        data[payload].fill(0);
        let input = output(&format!("bad-{name}"));
        let target = output(&format!("prior-{name}"));
        fs::write(&input, data).unwrap();
        fs::write(&target, b"previous").unwrap();
        let mut reader = VideoReader::open(&input, Arc::default()).unwrap();
        let audio = AudioSource {
            path: &input,
            start: (0, 1),
        };
        let mut written = 0;
        let result = write_output(&input, &target, |draft| {
            let mut writer =
                VideoWriter::create(draft, (90, 160), 30, Some(audio), Arc::default())?;
            for i in 0..reader.pts.len() {
                writer.write(&reader.frame(i)?, i as i64, 1)?;
                written += 1;
            }
            writer.finish().map_err(Into::into)
        });
        assert!(written > 0 && result.is_err(), "{name}: {result:?}");
        assert_eq!(fs::read(&target).unwrap(), b"previous");
        drop(reader);
        fs::remove_file(input).unwrap();
        fs::remove_file(target).unwrap();
    }
}

#[test]
fn cancelled_video_writer_leaves_target_untouched() {
    let source = Path::new(MOVIE);
    let path = output("cancel");
    let flag = Arc::new(AtomicBool::new(false));
    let mut reader = VideoReader::open(source, flag.clone()).unwrap();
    fs::write(&path, b"previous").unwrap();
    let result = write_output(source, &path, |draft| {
        let mut writer = VideoWriter::create(draft, (90, 160), 30, None, flag.clone())?;
        for i in 0..4 {
            writer.write(&reader.frame(i)?, i as i64, 1)?;
        }
        flag.store(true, Ordering::Relaxed);
        writer.finish().map_err(Into::into)
    });
    assert_eq!(result.unwrap_err(), "Cancelled");
    assert_eq!(fs::read(&path).unwrap(), b"previous");
    fs::remove_file(path).unwrap();
}

// Generated locally with FFmpeg:
// ffmpeg -f lavfi -i testsrc2=s=64x36:r=4:d=1 -vf setsar=2/1 -c:v libx264 -threads 2 -pix_fmt yuv420p base.mp4
// ffmpeg -display_rotation 90 -i base.mp4 -c copy rotated.mp4
// ffmpeg -f lavfi -i color=c=red:s=16x16:d=0.1 -f lavfi -i anullsrc=r=48000:cl=mono:d=0.1 -map 1:a -map 0:v -c:a aac -c:v mjpeg -frames:v 1 -disposition:v attached_pic cover-only.mp4
// ffmpeg -i cover-only.mp4 -i rotated.mp4 -map 0:v -map 1:v -c copy -disposition:v:0 attached_pic -disposition:v:1 default cover-and-movie.mp4
#[test]
fn attached_cover_is_not_video_and_sar_precedes_rotation() {
    let path = Path::new("tests/fixtures/cover-and-movie.mp4");
    let mut reader = VideoReader::open(path, Arc::default()).unwrap();
    assert_eq!((reader.width, reader.height), (36, 128));
    assert_eq!(reader.pts.len(), 4);
    assert_eq!(reader.frame(2).unwrap().dimensions(), (36, 128));
    let poster = Path::new("tests/fixtures/cover-only.mp4");
    assert!(VideoReader::open(poster, Arc::default()).is_err());
}

#[test]
fn cancellation_and_audio_errors_never_request_encoder_retry() {
    let path = output("classification");
    let flag = Arc::new(AtomicBool::new(true));
    let err =
        VideoWriter::create_with_encoder(&path, (320, 180), 30, None, flag.clone(), Encoder::Nvenc);
    assert!(matches!(err,Err(VideoError::Other(message)) if message=="Cancelled"));
    flag.store(false, Ordering::Relaxed);
    let missing = AudioSource {
        path: Path::new("tests/fixtures/missing-audio.bin"),
        start: (0, 1),
    };
    let err = VideoWriter::create_with_encoder(
        &path,
        (320, 180),
        30,
        Some(missing),
        flag,
        Encoder::Nvenc,
    );
    assert!(matches!(err, Err(VideoError::Other(_))));
    assert!(!path.exists());
}
