// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

//! DirectCompute consumes the calibrated CPU cells. Each worker owns its own device.
use super::{Cell, Renderer, resample};
use crate::profile;
use image::DynamicImage;
use std::{
    ffi::{CStr, c_char, c_void},
    ptr::NonNull,
};

#[repr(C)]
struct Frame {
    cols: u32,
    rows: u32,
    cw: u32,
    ch: u32,
    dw: u32,
    dh: u32,
    glyphs: u32,
    background: u32,
    cells: *const u32,
    masks: *const u8,
    blend: [*const u8; 3],
    fx: *const i32,
    fy: *const i32,
    nx: u32,
    ny: u32,
}

unsafe extern "C" {
    fn gpu_open(
        adapter: *mut c_char,
        adapter_cap: usize,
        error: *mut c_char,
        cap: usize,
    ) -> *mut c_void;
    fn gpu_close(device: *mut c_void);
    fn gpu_render(
        device: *mut c_void,
        frame: *const Frame,
        pixels: *mut u8,
        error: *mut c_char,
        cap: usize,
    ) -> i32;
}

fn message(buf: &[u8]) -> String {
    CStr::from_bytes_until_nul(buf).map_or_else(
        |_| "Direct3D 11 error".into(),
        |s| s.to_string_lossy().into_owned(),
    )
}

#[derive(Default)]
struct Axis {
    dims: (usize, usize),
    data: Vec<i32>,
}

impl Axis {
    fn coefficients(&mut self, src: usize, dst: usize) -> (*const i32, u32) {
        if src == dst {
            return (std::ptr::null(), 0);
        }
        if self.dims != (src, dst) {
            self.data.clear();
            self.data.resize(3 * dst, 0);
            for (i, (start, weights)) in resample::filters(src, dst).into_iter().enumerate() {
                let offset = self.data.len();
                self.data[i * 3..i * 3 + 3].copy_from_slice(&[
                    start as i32,
                    weights.len() as i32,
                    offset as i32,
                ]);
                self.data.extend(weights);
            }
            self.dims = (src, dst);
        }
        (self.data.as_ptr(), self.data.len() as u32)
    }
}

struct Device {
    handle: NonNull<c_void>,
    cells: Vec<u32>,
    x: Axis,
    y: Axis,
}

impl Drop for Device {
    fn drop(&mut self) {
        // SAFETY: this is the only owner of the handle returned by gpu_open.
        unsafe {
            gpu_close(self.handle.as_ptr());
        }
    }
}
impl Device {
    fn open() -> Result<Self, String> {
        let _init = profile::span("device_open_us");
        let mut name = [0u8; 256];
        let mut error = [0u8; 256];
        // SAFETY: both output arrays are valid for the duration of gpu_open.
        let ptr = unsafe {
            gpu_open(
                name.as_mut_ptr().cast(),
                name.len(),
                error.as_mut_ptr().cast(),
                error.len(),
            )
        };
        let handle = NonNull::new(ptr).ok_or_else(|| message(&error))?;
        profile::note("adapter", &message(&name));
        Ok(Self {
            handle,
            cells: Vec::new(),
            x: Axis::default(),
            y: Axis::default(),
        })
    }

    fn compose(
        &mut self,
        r: &Renderer,
        cells: &[Cell],
        dw: u32,
        dh: u32,
    ) -> Result<DynamicImage, String> {
        let _dispatch = profile::span("gpu_compose_readback_us");
        self.cells.clear();
        self.cells.extend(cells.iter().map(|c| {
            let [red, green, blue] = c.ink;
            u32::from_le_bytes([if c.active { c.id as u8 } else { 255 }, red, green, blue])
        }));
        let (fx, nx) = self
            .x
            .coefficients(r.cw * r.s.columns as usize, dw as usize);
        let (fy, ny) = self.y.coefficients(r.ch * r.rows as usize, dh as usize);
        let blend = if let Some(c) = &r.calibration {
            c.blend.each_ref().map(|lut| lut.as_ptr())
        } else {
            [std::ptr::null(); 3]
        };
        let [red, green, blue] = super::color(&r.s.background)?;
        let frame = Frame {
            cols: r.s.columns,
            rows: r.rows,
            cw: r.cw as u32,
            ch: r.ch as u32,
            dw,
            dh,
            glyphs: r.ramp.len() as u32,
            background: u32::from_le_bytes([red, green, blue, 0]),
            cells: self.cells.as_ptr(),
            masks: r.masks.as_ptr(),
            blend,
            fx,
            fy,
            nx,
            ny,
        };
        let mut result =
            super::raster_buffer(dw as usize * dh as usize * if r.s.transparent { 4 } else { 3 });
        let mut error = [0u8; 256];
        // SAFETY: every slice is live, sized by the validated grid, and borrowed only for this call.
        let ok = unsafe {
            gpu_render(
                self.handle.as_ptr(),
                &frame,
                result.as_mut_ptr(),
                error.as_mut_ptr().cast(),
                error.len(),
            )
        };
        if ok != 1 {
            return Err(message(&error));
        }
        Ok(if r.s.transparent {
            DynamicImage::ImageRgba8(image::RgbaImage::from_raw(dw, dh, result).unwrap())
        } else {
            DynamicImage::ImageRgb8(image::RgbImage::from_raw(dw, dh, result).unwrap())
        })
    }
}

#[derive(Default)]
pub struct Graphics {
    device: Option<Result<Device, String>>,
    pub(super) verified: bool,
    #[cfg(test)]
    pub(super) lose_next: bool,
}

impl Graphics {
    pub fn failure(&self) -> Option<&str> {
        self.device
            .as_ref()
            .and_then(|d| d.as_ref().err())
            .map(String::as_str)
    }
    pub(super) fn reject(&mut self, why: String) {
        profile::note("graphics_fallback", &why);
        self.device = Some(Err(why));
    }
    pub(super) fn paint(
        &mut self,
        r: &Renderer,
        cells: &[Cell],
        w: u32,
        h: u32,
    ) -> Option<DynamicImage> {
        let device = self.device.get_or_insert_with(Device::open);
        let dev = match device {
            Ok(dev) => dev,
            Err(reason) => {
                profile::note("graphics_fallback", reason);
                return None;
            }
        };
        #[cfg(test)]
        if std::mem::take(&mut self.lose_next) {
            self.reject("Simulated device loss".into());
            return None;
        }
        match dev.compose(r, cells, w, h) {
            Ok(img) => Some(img),
            Err(msg) => {
                self.reject(msg);
                None
            }
        }
    }
}
