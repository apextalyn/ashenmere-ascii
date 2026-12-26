// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

#![cfg_attr(all(windows, not(debug_assertions)), windows_subsystem = "windows")]

mod app;
mod slint_ui;

use ashenmere_ascii::{
    media,
    source::{Source, extension},
};
use std::{
    path::Path,
    sync::{
        Arc, LazyLock,
        atomic::{AtomicBool, Ordering},
    },
};

static CANCEL: LazyLock<Arc<AtomicBool>> = LazyLock::new(|| Arc::new(AtomicBool::new(false)));

unsafe extern "system" fn stop(code: u32) -> i32 {
    if code > 1 {
        return 0;
    }
    CANCEL.store(true, Ordering::Relaxed);
    1
}

fn cli(args: &[std::ffi::OsString]) -> Result<(), String> {
    let flag = args[0].to_str().unwrap_or("");
    if flag == "--ffmpeg" && args.len() == 1 {
        println!("{}", media::configuration());
        return Ok(());
    }
    if !matches!(
        (flag, args.len()),
        ("--render" | "--export", 3) | ("--video", 3 | 5)
    ) {
        return Err("Use --export INPUT OUTPUT.png|txt|gif|apng|mp4, --render INPUT OUTPUT.png|txt, --video INPUT OUTPUT.mp4 [WIDTH HEIGHT] or --ffmpeg.".into());
    }
    let destination = Path::new(&args[2]);
    let mut format = extension(destination);
    if flag == "--video" && format != "mp4" {
        return Err("Use an MP4 destination.".into());
    }
    if flag == "--render" && !matches!(format.as_str(), "png" | "txt") {
        return Err("Use PNG or TXT.".into());
    }

    let cancel = CANCEL.clone();
    // SAFETY: the handler is static and only writes an initialized atomic flag.
    unsafe {
        windows_sys::Win32::System::Console::SetConsoleCtrlHandler(Some(stop), 1);
    }
    let mut source = Source::open(Path::new(&args[1]), cancel, None)?;
    let input = &source.info.input;
    if flag == "--export" && format == "png" && input.format == "APNG" {
        format = "apng".into();
    }
    let mut settings = input.settings.clone();
    if args.len() == 5 {
        settings.width = args[3]
            .to_string_lossy()
            .parse()
            .map_err(|_| "Invalid width.")?;
        settings.height = args[4]
            .to_string_lossy()
            .parse()
            .map_err(|_| "Invalid height.")?;
        settings.columns = (settings.width / 10).clamp(20, 200);
    }
    let count = source.export(
        destination,
        &settings,
        input.timing,
        &format,
        None,
        |_, _| {},
    )?;
    println!("{count} frames exported");
    Ok(())
}

fn main() -> std::process::ExitCode {
    // SAFETY: before any runtime-loaded driver, restrict this process to Windows system DLLs.
    unsafe {
        use windows_sys::Win32::System::LibraryLoader::{
            LOAD_LIBRARY_SEARCH_SYSTEM32, SetDefaultDllDirectories,
        };
        SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_SYSTEM32);
    }
    media::initialize();
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    let result = if args
        .first()
        .is_some_and(|s| s.to_string_lossy().starts_with("--"))
    {
        // SAFETY: only attach to the invoking process for explicit CLI requests.
        unsafe {
            windows_sys::Win32::System::Console::AttachConsole(u32::MAX);
        }
        let result = cli(&args);
        ashenmere_ascii::profile::finish();
        result
    } else {
        slint_ui::run(args.first().map(Path::new))
    };
    match result {
        Ok(()) => std::process::ExitCode::SUCCESS,
        Err(message) => {
            eprintln!("{message}");
            std::process::ExitCode::FAILURE
        }
    }
}
