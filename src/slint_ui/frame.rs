// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

//! Keep winit's Windows styles, work-area handling and system commands on a Slint title bar.
use super::{Editor, TitleHit};
use slint::winit_030::WinitWindowAccessor;
use slint::winit_030::winit::{
    dpi::PhysicalPosition,
    raw_window_handle::{HasWindowHandle, RawWindowHandle},
    window::Window,
};
use slint::{ComponentHandle, Weak};
use windows_sys::Win32::{
    Foundation::{HWND, LPARAM, LRESULT, POINT, RECT, WPARAM},
    Graphics::Gdi::{
        GetMonitorInfoW, MONITOR_DEFAULTTONEAREST, MONITORINFO, MonitorFromWindow, ScreenToClient,
    },
    UI::{
        HiDpi::{GetDpiForWindow, GetSystemMetricsForDpi},
        Input::KeyboardAndMouse::{TME_LEAVE, TME_NONCLIENT, TRACKMOUSEEVENT, TrackMouseEvent},
        Shell::{DefSubclassProc, RemoveWindowSubclass, SetWindowSubclass},
        WindowsAndMessaging::*,
    },
};

fn fit(origin: i32, end: i32, preferred: u32, margin: i32) -> (i32, u32) {
    let size = preferred.min((end - origin - margin).max(1) as u32);
    (origin + (end - origin - size as i32) / 2, size)
}

fn edge(p: POINT, bounds: RECT, border: i32) -> Option<u32> {
    let left = p.x < border;
    let right = p.x >= bounds.right - border;
    Some(if p.y < border {
        if left {
            HTTOPLEFT
        } else if right {
            HTTOPRIGHT
        } else {
            HTTOP
        }
    } else if p.y >= bounds.bottom - border {
        if left {
            HTBOTTOMLEFT
        } else if right {
            HTBOTTOMRIGHT
        } else {
            HTBOTTOM
        }
    } else if left {
        HTLEFT
    } else if right {
        HTRIGHT
    } else {
        return None;
    })
}

fn client_point(hwnd: HWND, pos: LPARAM) -> Option<POINT> {
    // Desktop coordinates can be negative on monitors left of or above the primary one.
    let mut p = POINT {
        x: pos as i16 as i32,
        y: (pos >> 16) as i16 as i32,
    };
    // SAFETY: hwnd belongs to this callback and p is writable.
    (unsafe { ScreenToClient(hwnd, &mut p) } != 0).then_some(p)
}

fn hit_test(hwnd: HWND, ui: &Editor, pos: LPARAM) -> u32 {
    let Some(p) = client_point(hwnd, pos) else {
        return HTCLIENT;
    };
    let mut bounds = RECT::default();
    // SAFETY: hwnd belongs to this callback and bounds is writable.
    unsafe {
        if GetClientRect(hwnd, &mut bounds) == 0 {
            return HTCLIENT;
        }
        if IsZoomed(hwnd) == 0 {
            let dpi = GetDpiForWindow(hwnd);
            let border = GetSystemMetricsForDpi(SM_CXSIZEFRAME, dpi)
                + GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi);
            if let Some(hit) = edge(p, bounds, border) {
                return hit;
            }
        }
    }
    match ui.invoke_title_hit(p.x, p.y) {
        TitleHit::Client => HTCLIENT,
        TitleHit::Caption => HTCAPTION,
        TitleHit::Menu => HTSYSMENU,
        TitleHit::Maximize => HTMAXBUTTON,
    }
}

fn update_motion(ui: &Editor) {
    let mut enabled = 1i32;
    // SAFETY: SPI_GETCLIENTAREAANIMATION writes a BOOL.
    unsafe { SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, (&raw mut enabled).cast(), 0) };
    ui.set_motion_allowed(enabled != 0);
}

unsafe extern "system" fn frame_proc(
    hwnd: HWND,
    msg: u32,
    wp: WPARAM,
    lp: LPARAM,
    id: usize,
    data: usize,
) -> LRESULT {
    let weak = data as *mut Weak<Editor>;
    // SAFETY: install transfers one weak handle to this window until WM_NCDESTROY.
    unsafe {
        if msg == WM_NCDESTROY {
            RemoveWindowSubclass(hwnd, Some(frame_proc), id);
            drop(Box::from_raw(weak));
        } else if let Some(ui) = (*weak).upgrade() {
            match msg {
                WM_NCHITTEST => return hit_test(hwnd, &ui, lp) as LRESULT,
                WM_NCLBUTTONDOWN if wp as u32 == HTSYSMENU => {
                    PostMessageW(hwnd, WM_SYSCOMMAND, SC_KEYMENU as WPARAM, b' ' as LPARAM);
                    return 0;
                }
                // HTMAXBUTTON enables Snap. Give winit the press so its usual capture handles drag-out and release.
                WM_NCLBUTTONDOWN | WM_NCLBUTTONDBLCLK if wp as u32 == HTMAXBUTTON => {
                    let Some(p) = client_point(hwnd, lp) else {
                        return 0;
                    };
                    let xy = ((p.y as LPARAM) << 16) | (p.x as u16 as LPARAM);
                    DefSubclassProc(hwnd, WM_MOUSEMOVE, 0, xy);
                    return DefSubclassProc(hwnd, WM_LBUTTONDOWN, 1, xy);
                }
                WM_NCRBUTTONUP if matches!(wp as u32, HTCAPTION | HTSYSMENU) => {
                    let Some(p) = client_point(hwnd, lp) else {
                        return 0;
                    };
                    ui.window().with_winit_window(|window| {
                        window.show_window_menu(PhysicalPosition::new(p.x, p.y));
                    });
                    return 0;
                }
                WM_NCMOUSEMOVE if wp as u32 == HTMAXBUTTON => {
                    if !ui.get_max_hover() {
                        let mut track = TRACKMOUSEEVENT {
                            cbSize: size_of::<TRACKMOUSEEVENT>() as u32,
                            dwFlags: TME_NONCLIENT | TME_LEAVE,
                            hwndTrack: hwnd,
                            dwHoverTime: 0,
                        };
                        ui.set_max_hover(TrackMouseEvent(&mut track) != 0);
                    }
                }
                WM_NCMOUSEMOVE | WM_NCMOUSELEAVE | WM_MOUSEMOVE => {
                    if ui.get_max_hover() {
                        ui.set_max_hover(false);
                    }
                }
                WM_SETTINGCHANGE => update_motion(&ui),
                _ => {}
            }
        }
        DefSubclassProc(hwnd, msg, wp, lp)
    }
}

pub(super) fn install(ui: &Editor, window: &Window) -> bool {
    let Ok(handle) = window.window_handle() else {
        return false;
    };
    let RawWindowHandle::Win32(win) = handle.as_raw() else {
        return false;
    };
    let hwnd = win.hwnd.get() as HWND;
    let weak = Box::into_raw(Box::new(ui.as_weak()));
    let mut monitor = MONITORINFO {
        cbSize: size_of::<MONITORINFO>() as u32,
        ..Default::default()
    };
    update_motion(ui);
    // SAFETY: the first winit redraw runs on the thread that owns this window.
    unsafe {
        if SetWindowSubclass(hwnd, Some(frame_proc), 0, weak as usize) == 0 {
            drop(Box::from_raw(weak));
            return false;
        }
        let screen = MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST);
        if IsZoomed(hwnd) == 0 && GetMonitorInfoW(screen, &mut monitor) != 0 {
            let work = monitor.rcWork;
            let size = window.inner_size();
            let margin = (24. * ui.window().scale_factor()).round() as i32;
            let (x, w) = fit(work.left, work.right, size.width, margin);
            let (y, h) = fit(work.top, work.bottom, size.height, margin);
            ui.window().set_size(slint::PhysicalSize::new(w, h));
            window.set_outer_position(PhysicalPosition::new(x, y));
        }
    }
    true
}

#[test]
fn frame_uses_work_area_and_every_resize_direction() {
    assert_eq!(fit(-1920, 0, 1190, 24), (-1555, 1190));
    assert_eq!(fit(-1080, -40, 1580, 48), (-1056, 992));
    let rect = RECT {
        right: 1190,
        bottom: 790,
        ..Default::default()
    };
    for (y, row) in [
        (0, [HTTOPLEFT, HTTOP, HTTOPRIGHT]),
        (50, [HTLEFT, HTCLIENT, HTRIGHT]),
        (789, [HTBOTTOMLEFT, HTBOTTOM, HTBOTTOMRIGHT]),
    ] {
        for (x, expected) in [0, 800, 1189].into_iter().zip(row) {
            assert_eq!(edge(POINT { x, y }, rect, 8).unwrap_or(HTCLIENT), expected);
        }
    }
}
