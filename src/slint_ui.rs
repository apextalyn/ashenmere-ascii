// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

mod frame;
mod licenses;

use crate::app::{Action, App};
use slint::winit_030::{EventResult, WinitWindowAccessor, winit::event::WindowEvent};
use slint::{
    CloseRequestResponse, Color, ComponentHandle, Image, SharedPixelBuffer, SharedString, Timer,
    TimerMode, VecModel,
};
use std::{cell::RefCell, rc::Rc, time::Duration};

slint::slint! {
    #[edition = "1.19"]
    export {Artwork, Editor, LicenseBook, Setting, Values, Bounds, Command, TitleHit} from "ui/editor.slint";
}

impl Setting {
    fn key(self) -> &'static str {
        match self {
            Self::Ramp => "ramp",
            Self::Custom => "custom",
            Self::Columns => "columns",
            Self::Ratio => "font_ratio",
            Self::Luminance => "luminance",
            Self::Color => "color",
            Self::Background => "background",
            Self::GradientLow => "gradient_low",
            Self::GradientHigh => "gradient_high",
            Self::Brightness => "brightness",
            Self::Contrast => "contrast",
            Self::Gamma => "gamma",
            Self::Saturation => "saturation",
            Self::Sharpen => "sharpen",
            Self::Invert => "invert",
            Self::Transparent => "transparent",
            Self::Fit => "fit",
            Self::ColorLift => "color_lift",
            Self::Canvas => "canvas",
            Self::Width => "width",
            Self::Height => "height",
            Self::Format => "format",
            Self::Zoom => "zoom",
            Self::Fps => "fps",
            Self::Start => "start",
            Self::Duration => "seconds",
            Self::Looping => "loop",
            Self::Audio => "keep_audio",
            Self::Renderer => "renderer",
            Self::Encoder => "encoder",
        }
    }
}

fn tint(hex: &str) -> Color {
    let rgb = u32::from_str_radix(hex.trim_start_matches('#'), 16).unwrap_or_default();
    Color::from_argb_encoded(rgb | 0xff000000)
}

fn values(app: &App) -> Values {
    let s = &app.settings;
    Values {
        ramp: s.ramp.as_str().into(),
        custom: s.custom.as_str().into(),
        columns: s.columns as i32,
        ratio: s.font_ratio as f32,
        luminance: s.luminance.into(),
        color: s.color.as_str().into(),
        background: s.background.as_str().into(),
        gradient_low: s.gradient_low.as_str().into(),
        gradient_high: s.gradient_high.as_str().into(),
        matte: tint(&s.background),
        low: tint(&s.gradient_low),
        high: tint(&s.gradient_high),
        brightness: s.brightness,
        contrast: s.contrast,
        gamma: s.gamma,
        saturation: s.saturation,
        sharpen: s.sharpen,
        invert: s.invert,
        transparent: s.transparent,
        fit: s.fit.as_str().into(),
        color_lift: s.color_lift,
        canvas: app.canvas.as_str().into(),
        width: s.width as i32,
        height: s.height as i32,
        format: app.format.as_str().into(),
        zoom: app.zoom.as_str().into(),
        fps: app.fps.as_str().into(),
        start: app.start.as_str().into(),
        duration: app.seconds.as_str().into(),
        looping: s.r#loop.as_str().into(),
        audio: s.keep_audio,
        renderer: app.acceleration.renderer as i32,
        encoder: app.acceleration.encoder as i32,
    }
}

fn clock(seconds: f64) -> String {
    let t = (seconds * 100.).round() as u64;
    format!("{:02}:{:02}.{:02}", t / 6000, t / 100 % 60, t % 100)
}

fn picture(frame: &image::RgbaImage) -> Image {
    Image::from_rgba8(SharedPixelBuffer::clone_from_slice(
        frame.as_raw(),
        frame.width(),
        frame.height(),
    ))
}

// Pre-filter the thin rim in premultiplied color. Lanczos leaves halos in the small corners.
fn scaled_logo(icon: Image, pixels: i32) -> Image {
    let Some(rgba) = icon.to_rgba8_premultiplied() else {
        return icon;
    };
    let size = pixels.clamp(1, rgba.width() as i32) as u32;
    let source = image::ImageBuffer::<image::Rgba<u8>, _>::from_raw(
        rgba.width(),
        rgba.height(),
        rgba.as_bytes(),
    )
    .expect("Slint provides packed RGBA pixels");
    let scaled =
        image::imageops::resize(&source, size, size, image::imageops::FilterType::CatmullRom);
    Image::from_rgba8_premultiplied(SharedPixelBuffer::clone_from_slice(
        scaled.as_raw(),
        size,
        size,
    ))
}

fn display(ui: &Editor, app: &App, redraw: bool) {
    ui.set_filename(app.name.as_str().into());
    ui.set_info(app.info.as_str().into());
    ui.set_summary(app.summary.as_str().into());
    ui.set_status(app.status.as_str().into());
    ui.set_loaded(app.loaded);
    ui.set_opening(app.opening);
    ui.set_mode(app.mode.into());
    ui.set_animated(app.animated);
    ui.set_has_audio(app.video && app.has_audio);
    ui.set_playing(app.playing);
    ui.set_monitor(app.monitor);
    ui.set_busy(app.busy);
    ui.set_can_copy(app.can_copy);
    ui.set_valid(app.valid);
    ui.set_crop_ready(!app.crop_image.is_empty());
    ui.set_cropped(!app.settings.crop.is_empty());
    ui.set_position(app.position as f32);
    ui.set_duration(app.duration as f32);
    ui.set_progress(app.progress.clamp(0., 1.));
    if app.animated {
        ui.set_clock(format!("{} / {}", clock(app.position), clock(app.duration)).into());
    }
    ui.set_data(values(app));
    if redraw {
        ui.set_preview(if app.loaded && !app.preview.is_empty() {
            picture(&app.preview)
        } else {
            Image::default()
        });
        ui.set_caption(if ui.get_bench() {
            format!("Ashenmere ASCII · {}", app.revision).into()
        } else {
            "Ashenmere ASCII".into()
        });
    }
}

fn begin_crop(ui: &Editor, app: &App) {
    let mut bounds = [0., 0., 1., 1.];
    for (out, v) in bounds.iter_mut().zip(app.settings.crop.split(',')) {
        if let Ok(value) = v.trim().parse::<f32>() {
            *out = value;
        }
    }
    let [left, top, right, bottom] = bounds;
    ui.set_crop_bounds(Bounds {
        left,
        top,
        right,
        bottom,
    });
    ui.set_crop_source(picture(&app.crop_image));
    ui.set_cropping(true);
}

pub fn run(path: Option<&std::path::Path>) -> Result<(), String> {
    let ui = Editor::new().map_err(|e| e.to_string())?;
    ui.global::<Artwork>().on_scaled_logo(scaled_logo);
    let scene = RefCell::new(ashenmere_ascii::render::Landscape::default());
    ui.global::<Artwork>()
        .on_landscape(move |width, water, phase| {
            let Ok(frame) = scene.borrow_mut().draw(width, water.then_some(phase)) else {
                return Image::default();
            };
            Image::from_rgb8(SharedPixelBuffer::clone_from_slice(
                frame.as_raw(),
                frame.width(),
                frame.height(),
            ))
        });
    ui.set_version(env!("CARGO_PKG_VERSION").into());
    ui.on_document(|license| {
        if license {
            include_str!("../LICENSE").into()
        } else {
            include_str!("../NOTICE.md").into()
        }
    });
    licenses::install(&ui);
    // Replacing a ComboBox model also resets its selection. The movie list is fixed.
    ui.set_formats(
        Rc::new(VecModel::from(
            ashenmere_ascii::source::MOTION_FORMATS
                .iter()
                .map(|&s| SharedString::from(s))
                .collect::<Vec<_>>(),
        ))
        .into(),
    );
    let weak = ui.as_weak();
    let state = App::new(path, move || {
        let _ = weak.upgrade_in_event_loop(|ui| ui.invoke_result_ready());
    });
    ui.set_bench(std::env::var_os("ASHEN_BENCH").is_some());
    display(&ui, &state, true);

    let app = Rc::new(RefCell::new(state));
    let timer = Rc::new(Timer::default());
    let send = {
        let timer = timer.clone();
        let app = app.clone();
        let weak = ui.as_weak();
        move |action: Action| {
            let (Some(ui), Ok(mut state)) = (weak.upgrade(), app.try_borrow_mut()) else {
                return;
            };
            let revision = state.revision;
            state.update(action);
            display(&ui, &state, state.revision != revision);
            if state.active() && !timer.running() {
                timer.restart();
            }
        }
    };

    let edit = send.clone();
    ui.on_edit(move |key, v| edit(Action::Edit(key.key(), v.to_string())));
    let seek = send.clone();
    ui.on_seek(move |t| seek(Action::Seek(t.into())));
    let crop = send.clone();
    ui.on_apply_crop(move |r| {
        crop(Action::Crop([
            r.left.into(),
            r.top.into(),
            r.right.into(),
            r.bottom.into(),
        ]))
    });

    let weak = ui.as_weak();
    let model = app.clone();
    let dispatch = send.clone();
    ui.on_dispatch(move |command| {
        let Some(ui) = weak.upgrade() else { return };
        dispatch(match command {
            Command::Open => Action::Open,
            Command::OpenProject => Action::OpenProject,
            Command::SaveProject => Action::SaveProject,
            Command::Save => Action::Export,
            Command::Copy => Action::Copy,
            Command::Reset => Action::Reset,
            Command::FullSource => Action::FullSource,
            Command::Cancel => Action::Cancel,
            Command::Original => Action::Mode(0),
            Command::Ascii => Action::Mode(1),
            Command::Compare => Action::Mode(2),
            Command::Play => Action::Play,
            Command::Monitor => Action::Monitor,
            Command::Restart => Action::Restart,
            Command::ClearCrop => Action::ClearCrop,
            Command::Crop => {
                if ui.get_playing() {
                    dispatch(Action::Play);
                }
                if let Ok(app) = model.try_borrow() {
                    begin_crop(&ui, &app);
                }
                return;
            }
            Command::Exit => {
                dispatch(Action::Cancel);
                if let Err(e) = ui.hide() {
                    ui.set_status(e.to_string().into());
                }
                return;
            }
        });
    });

    let weak = ui.as_weak();
    ui.window().on_close_requested(move || {
        if let Some(ui) = weak.upgrade()
            && (ui.get_busy() || ui.get_opening())
        {
            ui.set_ask_close(true);
            return CloseRequestResponse::KeepWindowShown;
        }
        CloseRequestResponse::HideWindow
    });

    let weak = ui.as_weak();
    // The first redraw has the native monitor and the effective Slint scale.
    let positioned = std::cell::Cell::new(false);
    ui.window().on_winit_window_event(move |_, event| {
        let Some(ui) = weak.upgrade() else {
            return EventResult::Propagate;
        };
        let accept = !ui.get_busy()
            && !ui.get_opening()
            && !ui.get_ask_close()
            && !ui.get_cropping()
            && !ui.get_showing_about();
        match event {
            WindowEvent::RedrawRequested if !positioned.replace(true) => {
                let installed = ui
                    .window()
                    .with_winit_window(|window| frame::install(&ui, window));
                if installed != Some(true) {
                    ui.set_custom_frame(false);
                }
            }
            WindowEvent::HoveredFile(_) => ui.set_hovering(accept),
            WindowEvent::HoveredFileCancelled => ui.set_hovering(false),
            WindowEvent::DroppedFile(path) => {
                ui.set_hovering(false);
                if accept {
                    send(Action::Drop(path.clone()));
                }
            }
            _ => {}
        }
        EventResult::Propagate
    });

    let ticking = Rc::downgrade(&timer);
    let model = app.clone();
    let weak = ui.as_weak();
    ui.on_result_ready(move || {
        let (Some(ui), Ok(mut app)) = (weak.upgrade(), model.try_borrow_mut()) else {
            return;
        };
        let revision = app.revision;
        if app.tick() {
            display(&ui, &app, app.revision != revision);
        }
        if !app.active()
            && let Some(timer) = ticking.upgrade()
        {
            timer.stop();
        }
    });
    let weak = ui.as_weak();
    timer.start(TimerMode::Repeated, Duration::from_millis(16), move || {
        if let Some(ui) = weak.upgrade() {
            ui.invoke_result_ready();
        }
    });
    if !app.borrow().active() {
        timer.stop();
    }
    let result = ui.run().map_err(|e| e.to_string());
    timer.stop();
    app.borrow_mut().shutdown();
    result
}

#[test]
fn logo_preserves_transparent_corners_at_display_sizes() {
    let source = image::load_from_memory(include_bytes!("../assets/ashenmere.png")).unwrap();
    let icon = picture(&source.into_rgba8());
    for size in [
        26, 30, 33, 34, 38, 39, 42, 44, 45, 52, 55, 60, 66, 82, 88, 164,
    ] {
        let logo = scaled_logo(icon.clone(), size).to_rgba8().unwrap();
        let n = size as usize;
        assert_eq!((logo.width(), logo.height()), (size as u32, size as u32));
        let pixels = logo.as_slice();
        for i in [0, n - 1, n * (n - 1), n * n - 1] {
            assert_eq!(pixels[i].a, 0, "corner at {size}px");
        }
        assert!(pixels[n / 2].r > pixels[n * 2 + n / 2].r, "rim at {size}px");
        assert_eq!(pixels[n / 2 * (n + 1)].a, 255);
    }
}

#[test]
fn timeline_rounds_before_splitting_seconds() {
    assert_eq!(clock(59.999), "01:00.00");
    assert_eq!(clock(3600.), "60:00.00");
}
