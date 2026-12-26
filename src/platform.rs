// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

use std::{
    fs,
    path::{Path, PathBuf},
    sync::atomic::{AtomicBool, AtomicU64, Ordering},
};

/// Commit only a closed, complete output on the same volume as its destination.
pub fn write_output<T>(
    source: &Path,
    destination: &Path,
    write: impl FnOnce(&Path) -> Result<T, String>,
) -> Result<T, String> {
    write_cancellable(source, destination, &AtomicBool::new(false), write)
}

/// Keep the destination reserved through the final cancellation check.
pub fn write_cancellable<T>(
    source: &Path,
    destination: &Path,
    cancel: &AtomicBool,
    write: impl FnOnce(&Path) -> Result<T, String>,
) -> Result<T, String> {
    static SEQ: AtomicU64 = AtomicU64::new(0);
    use std::os::windows::{ffi::OsStrExt, fs::OpenOptionsExt};
    use windows_sys::Win32::Storage::FileSystem::{MOVEFILE_WRITE_THROUGH, MoveFileExW};
    if cancel.load(Ordering::Acquire) {
        return Err("Cancelled".into());
    }
    let prior = if destination.try_exists().map_err(|e| e.to_string())? {
        if same_file::is_same_file(source, destination).map_err(|e| e.to_string())? {
            return Err("The output must not replace the input.".into());
        }
        // Keep another editor from changing the existing target during a long export.
        Some(
            fs::File::options()
                .read(true)
                .share_mode(1)
                .open(destination)
                .map_err(|e| format!("Cannot reserve the existing output ({e})"))?,
        )
    } else {
        None
    };
    let extension = destination
        .extension()
        .and_then(|v| v.to_str())
        .ok_or("Missing output extension.")?;
    require_space(destination.parent().unwrap_or(Path::new(".")), 0)?;
    let draft = destination.with_file_name(format!(
        ".ashenmere-{}-{}.{}",
        std::process::id(),
        SEQ.fetch_add(1, Ordering::Relaxed),
        extension
    ));
    fs::File::create_new(&draft).map_err(|e| format!("Cannot create output ({e})"))?;
    let result = write(&draft).and_then(|v| {
        fs::OpenOptions::new()
            .write(true)
            .open(&draft)
            .and_then(|f| f.sync_all())
            .map_err(|e| format!("Cannot flush output ({e})"))?;
        // A slow flush can outlast the user's decision to cancel.
        if cancel.load(Ordering::Acquire) {
            return Err("Cancelled".into());
        }
        if let Some(lease) = prior {
            drop(lease);
            fs::rename(&draft, destination).map_err(|e| format!("Cannot finish output ({e})"))?;
        } else {
            // Without REPLACE_EXISTING a file created during this transaction wins.
            let wide = |p: &Path| p.as_os_str().encode_wide().chain([0]).collect::<Vec<_>>();
            let from = wide(&draft);
            let to = wide(destination);
            // SAFETY: both UTF-16 paths remain terminated and alive throughout this call.
            if unsafe { MoveFileExW(from.as_ptr(), to.as_ptr(), MOVEFILE_WRITE_THROUGH) } == 0 {
                return Err(format!(
                    "Cannot finish output ({})",
                    std::io::Error::last_os_error()
                ));
            }
        }
        Ok(v)
    });
    if result.is_err() {
        let _ = fs::remove_file(draft);
    }
    result
}

pub fn open_licenses() -> Result<(), &'static str> {
    let exe = std::env::current_exe().map_err(|_| "Cannot locate the application folder.")?;
    let folder = exe.with_file_name("licenses");
    if !folder.is_dir() {
        return Err("The licenses folder is missing. Extract the entire portable ZIP.");
    }
    let windows = std::env::var_os("WINDIR").ok_or("Cannot locate Windows.")?;
    std::process::Command::new(Path::new(&windows).join("explorer.exe"))
        .arg(folder)
        .spawn()
        .map(|_| ())
        .map_err(|_| "Cannot open File Explorer. See the licenses folder next to the app.")
}

pub fn font() -> Result<PathBuf, String> {
    let path = PathBuf::from(std::env::var_os("WINDIR").ok_or("Missing Windows directory.")?)
        .join("Fonts/consola.ttf");
    if path.is_file() {
        Ok(path)
    } else {
        Err("Consolas Regular is required for Natural rendering.".into())
    }
}

#[cfg(windows)]
pub fn choose(extension: Option<&str>, save: bool) -> Result<Option<PathBuf>, String> {
    use std::{ffi::OsString, os::windows::ffi::OsStringExt};
    use windows_sys::Win32::UI::Controls::Dialogs::*;
    let (filter, ext) = match extension {
        Some("png") => ("PNG image\0*.png\0\0", "png\0"),
        Some("txt") => ("UTF-8 text\0*.txt\0\0", "txt\0"),
        Some("json") => ("Ashenmere project\0*.json\0\0", "json\0"),
        Some("mp4") => ("H.264 video\0*.mp4\0\0", "mp4\0"),
        Some("gif") => ("GIF animation\0*.gif\0\0", "gif\0"),
        Some("apng") => ("Animated PNG\0*.png;*.apng\0\0", "png\0"),
        Some(_) => return Err("Unsupported output.".into()),
        None => (
            "Media or Ashenmere projects\0*.png;*.jpg;*.jpeg;*.bmp;*.webp;*.gif;*.apng;*.mp4;*.mov;*.mkv;*.webm;*.avi;*.json\0\0",
            "\0",
        ),
    };
    let filter = filter.encode_utf16().collect::<Vec<_>>();
    let ext = ext.encode_utf16().collect::<Vec<_>>();
    let mut buffer = vec![0u16; 32768];
    let mut options = OPENFILENAMEW {
        lStructSize: std::mem::size_of::<OPENFILENAMEW>() as u32,
        // SAFETY: this is called only from the window thread.
        hwndOwner: unsafe { windows_sys::Win32::UI::Input::KeyboardAndMouse::GetActiveWindow() },
        lpstrFilter: filter.as_ptr(),
        lpstrFile: buffer.as_mut_ptr(),
        nMaxFile: buffer.len() as u32,
        lpstrDefExt: ext.as_ptr(),
        Flags: OFN_EXPLORER
            | OFN_NOCHANGEDIR
            | OFN_PATHMUSTEXIST
            | OFN_DONTADDTORECENT
            | if save {
                OFN_OVERWRITEPROMPT
            } else {
                OFN_FILEMUSTEXIST
            },
        ..Default::default()
    };
    // SAFETY: all buffers and double-NUL filter strings outlive the modal Win32 call.
    let ok = unsafe {
        if save {
            GetSaveFileNameW(&mut options)
        } else {
            GetOpenFileNameW(&mut options)
        }
    };
    if ok == 0 {
        // SAFETY: queried immediately after the common dialog returns.
        let error = unsafe { CommDlgExtendedError() };
        if error != 0 {
            return Err(format!("File dialog failed (0x{error:x})."));
        }
        return Ok(None);
    }
    let len = buffer
        .iter()
        .position(|&n| n == 0)
        .ok_or("Invalid selection.")?;
    Ok(Some(OsString::from_wide(&buffer[..len]).into()))
}

pub fn require_space(dir: &Path, bytes: u64) -> Result<(), String> {
    use std::{os::windows::ffi::OsStrExt, ptr::null_mut};
    use windows_sys::Win32::Storage::FileSystem::GetDiskFreeSpaceExW;
    let dir = if dir.as_os_str().is_empty() {
        Path::new(".")
    } else {
        dir
    };
    let path = dir.as_os_str().encode_wide().chain([0]).collect::<Vec<_>>();
    let mut free = 0;
    // SAFETY: path is terminated and free is writable for the entire call.
    if unsafe { GetDiskFreeSpaceExW(path.as_ptr(), &mut free, null_mut(), null_mut()) } == 0 {
        return Err(format!(
            "Cannot check free space ({})",
            std::io::Error::last_os_error()
        ));
    }
    if free < bytes.saturating_add(64 << 20) {
        return Err("Not enough disk space. Leave at least 64 MiB free.".into());
    }
    Ok(())
}

pub fn copy(text: &str) -> Result<(), String> {
    use windows_sys::Win32::{
        Foundation::GlobalFree,
        System::{DataExchange::*, Memory::*, Ole::CF_UNICODETEXT},
        UI::Input::KeyboardAndMouse::GetActiveWindow,
    };
    let chars: Vec<_> = text.encode_utf16().chain([0]).collect();
    // SAFETY: transfer ownership only on success. All other paths release the handle.
    unsafe {
        let owner = GetActiveWindow();
        if owner.is_null() || OpenClipboard(owner) == 0 {
            return Err("Clipboard busy. Try copying again.".into());
        }
        let memory = GlobalAlloc(GMEM_MOVEABLE, chars.len() * 2);
        let mut copied = false;
        if !memory.is_null() {
            let buffer = GlobalLock(memory).cast::<u16>();
            if !buffer.is_null() {
                buffer.copy_from_nonoverlapping(chars.as_ptr(), chars.len());
                GlobalUnlock(memory);
                copied = EmptyClipboard() != 0
                    && !SetClipboardData(CF_UNICODETEXT.into(), memory).is_null();
            }
            if !copied {
                GlobalFree(memory);
            }
        }
        CloseClipboard();
        if !copied {
            return Err("Could not copy the ASCII text.".into());
        }
    }
    Ok(())
}
