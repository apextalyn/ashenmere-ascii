// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

//! Presentation order and half-open intervals shared by playback and export.
use num_rational::Ratio;
use std::sync::atomic::{AtomicBool, Ordering};

pub type Time = Ratio<i64>;
const ZERO: Time = Time::new_raw(0, 1);
const NANO: u32 = 1_000_000_000;
// FFmpeg's MOV muxer rewrites a DTS gap of INT_MAX ticks to one tick.
pub(crate) const MAX_MP4_TICKS: i64 = i32::MAX as i64 - 1;
pub const MAX_FRAMES: usize = 432_000;

pub fn ticks(time: Time, scale: u32) -> i64 {
    let n = *time.numer() as i128 * scale as i128;
    let d = *time.denom() as i128;
    (n + d / 2)
        .div_euclid(d)
        .clamp(i64::MIN as i128, i64::MAX as i128) as i64
}

fn limited(t: Time) -> Time {
    if *t.denom() > NANO as i64 {
        Time::new(ticks(t, NANO), NANO as i64)
    } else {
        t
    }
}

// Denominators of successive APNG frames can be mutually prime. Bound accumulated
// precision to nanoseconds only when the exact common timescale exceeds the limit.
pub(crate) fn add(a: Time, b: Time) -> Time {
    let n = *a.numer() as i128 * *b.denom() as i128 + *b.numer() as i128 * *a.denom() as i128;
    let d = *a.denom() as i128 * *b.denom() as i128;
    if d <= NANO as i128 && i64::try_from(n).is_ok() {
        return Time::new(n as i64, d as i64);
    }
    let exact = Ratio::new(n, d);
    let (n, d) = (*exact.numer(), *exact.denom());
    if d <= NANO as i128 && i64::try_from(n).is_ok() {
        return Time::new(n as i64, d as i64);
    }
    Time::new(
        ((n * NANO as i128 + d / 2).div_euclid(d)) as i64,
        NANO as i64,
    )
}

#[derive(Clone, Debug)]
pub struct Timeline {
    pub pts: Vec<Time>,
    pub end: Time,
    video: bool,
}

impl Timeline {
    pub fn new(mut pts: Vec<Time>, end: Time) -> Result<Self, String> {
        for t in &mut pts {
            *t = limited(*t);
        }
        let end = limited(end);
        if pts.first() != Some(&ZERO)
            || pts.windows(2).any(|p| p[1] <= p[0])
            || end <= *pts.last().unwrap()
            || end > Time::from_integer(i32::MAX as i64)
        {
            return Err(
                "The source needs increasing frame timestamps and a positive end time.".into(),
            );
        }
        Ok(Self {
            pts,
            end,
            video: false,
        })
    }

    pub fn from_ticks(pts: &[i64], end: i64, base: Time) -> Result<Self, String> {
        let origin = *pts.first().ok_or("The video has no frames.")?;
        if base <= ZERO {
            return Err("Invalid video time base.".into());
        }
        let convert = |p: i64| {
            let n = p
                .checked_sub(origin)
                .and_then(|v| v.checked_mul(*base.numer()))
                .ok_or("The video timestamp is out of range.")?;
            Ok::<_, String>(limited(Time::new(n, *base.denom())))
        };
        let mut result = Self::new(
            pts.iter().copied().map(convert).collect::<Result<_, _>>()?,
            convert(end)?,
        )?;
        result.video = true;
        Ok(result)
    }

    pub fn index_at(&self, t: Time) -> usize {
        self.pts.partition_point(|&p| p <= t).saturating_sub(1)
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Frame {
    pub index: usize,
    pub start: Time,
    pub end: Time,
}

#[derive(Clone, Debug)]
pub struct Plan {
    pub frames: Vec<Frame>,
    pub(crate) apng_delays: Vec<(u16, u16)>,
}

impl Plan {
    pub fn new(
        source: &Timeline,
        start: Time,
        seconds: Time,
        fps: Option<Time>,
        ping_pong: bool,
        format: &str,
    ) -> Result<Self, String> {
        Self::new_cancellable(
            source,
            start,
            seconds,
            fps,
            ping_pong,
            format,
            &AtomicBool::new(false),
        )
    }

    pub fn new_cancellable(
        source: &Timeline,
        start: Time,
        seconds: Time,
        fps: Option<Time>,
        ping_pong: bool,
        format: &str,
        cancel: &AtomicBool,
    ) -> Result<Self, String> {
        let check = || {
            if cancel.load(Ordering::Relaxed) {
                Err("Cancelled.")
            } else {
                Ok(())
            }
        };
        check()?;
        if start >= source.end {
            return Err("Start must be before the end of the source.".into());
        }
        if start < ZERO
            || seconds <= ZERO
            || seconds > Time::from_integer(3600)
            || fps.is_some_and(|r| r < Time::from_integer(1) || r > Time::from_integer(120))
        {
            return Err("Invalid clip range or frame rate.".into());
        }
        let start = limited(start);
        let duration = limited(seconds).min(add(source.end, -start));
        if duration <= ZERO {
            return Err("The clip has no frames.".into());
        }
        let mut frames = Vec::new();
        let mut pos = ZERO;
        let mut index = source.index_at(start);
        let rate = fps.map(limited);
        while pos < duration {
            check()?;
            if frames.len() >= MAX_FRAMES {
                return Err("Too many frames in the selected clip.".into());
            }
            let mut end = if let Some(rate) = rate {
                Time::new((frames.len() as i64 + 1) * rate.denom(), *rate.numer())
            } else {
                add(
                    source.pts.get(index + 1).copied().unwrap_or(source.end),
                    -start,
                )
            };
            // CFR video pads the last sample to a full period. Animated inputs
            // and variable holds keep the exact final partial interval.
            if !source.video || rate.is_none() {
                end = end.min(duration);
            }
            if end <= pos {
                return Err("Two source timestamps overlap.".into());
            }
            frames.push(Frame {
                index,
                start: pos,
                end,
            });
            pos = end;
            if pos < duration {
                index = if rate.is_some() {
                    source.index_at(add(start, pos))
                } else {
                    index + 1
                };
            }
        }
        if ping_pong && frames.len() > 2 {
            // Reflect the original boundaries. Rounding each reversed period separately
            // accumulates drift when an exact custom FPS needs sub-nanosecond precision.
            let mirror = add(pos, frames[frames.len() - 2].end);
            for j in (1..frames.len() - 1).rev() {
                check()?;
                let f = frames[j];
                let end = add(mirror, -f.start);
                frames.push(Frame {
                    index: f.index,
                    start: pos,
                    end,
                });
                pos = end;
            }
        }
        let mut apng_delays = Vec::new();
        if format == "gif" {
            let mut last = 0;
            let mut quantized = Vec::with_capacity(frames.len());
            for (i, f) in frames.iter().enumerate() {
                check()?;
                let target = ticks(f.end, 100).max(i64::from(i + 1 == frames.len()));
                while last < target {
                    let next = target.min(last + u16::MAX as i64);
                    quantized.push(Frame {
                        index: f.index,
                        start: Time::new(last, 100),
                        end: Time::new(next, 100),
                    });
                    last = next;
                }
            }
            frames = quantized;
        } else if format == "apng" {
            let mut elapsed = ZERO;
            for f in &mut frames {
                check()?;
                let delay = apng_delay(add(f.end, -elapsed));
                apng_delays.push((*delay.numer() as u16, *delay.denom() as u16));
                f.start = elapsed;
                elapsed = add(elapsed, delay);
                f.end = elapsed;
            }
        }
        let plan = Self {
            frames,
            apng_delays,
        };
        if format == "mp4" {
            let scale = plan.timescale();
            for f in &plan.frames {
                check()?;
                if ticks(f.start, scale) >= ticks(f.end, scale) {
                    return Err("The frame intervals exceed MP4 precision.".into());
                }
            }
        }
        Ok(plan)
    }

    pub fn duration(&self) -> Time {
        self.frames.last().unwrap().end
    }

    pub fn frame_at(&self, t: Time) -> Frame {
        self.frames[self
            .frames
            .partition_point(|f| f.start <= t)
            .saturating_sub(1)]
    }

    pub fn timescale(&self) -> u32 {
        let mut scale = 1;
        for f in &self.frames {
            let d = *f.end.denom();
            if scale % d != 0 {
                scale = Time::new(scale, d).numer().saturating_mul(d);
                if scale >= i64::from(NANO) {
                    scale = i64::from(NANO);
                    break;
                }
            }
        }
        let scale = scale as u32;
        let longest = self
            .frames
            .iter()
            .map(|f| ticks(f.end, scale) - ticks(f.start, scale))
            .max()
            .unwrap_or(0);
        if longest <= MAX_MP4_TICKS {
            return scale;
        }
        // Rounding both endpoints can understate the longest hold by up to one tick.
        (MAX_MP4_TICKS * i64::from(scale) / (longest + 1)) as u32
    }
}

// Closest continued-fraction approximation that fits both APNG delay fields.
fn apng_delay(value: Time) -> Time {
    const MAX: i64 = u16::MAX as i64;
    let value = value.clamp(Time::new(1, MAX), Time::from_integer(MAX));
    let (mut n, mut d) = (*value.numer(), *value.denom());
    if n <= MAX && d <= MAX {
        return value;
    }
    let (mut a, mut b, mut c, mut e) = (0, 1, 1, 0);
    let k = loop {
        let k = n / d;
        // Bound both fields directly. A rounded-down numerator can still fit
        // when the exact value times the candidate denominator exceeds MAX.
        let bound = (MAX - a)
            .checked_div(c)
            .unwrap_or(i64::MAX)
            .min((MAX - b).checked_div(e).unwrap_or(i64::MAX));
        if k > bound {
            break bound;
        }
        (a, b, c, e) = (c, e, a + k * c, b + k * e);
        (n, d) = (d, n % d);
        if d == 0 {
            return Time::new(c, e);
        }
    };
    let lower = Time::new(a + k * c, b + k * e);
    let upper = Time::new(c, e);
    let distance = |r: Time| {
        (*r.numer() as i128 * *value.denom() as i128 - *value.numer() as i128 * *r.denom() as i128)
            .abs()
    };
    if distance(lower) * (*upper.denom() as i128) < distance(upper) * (*lower.denom() as i128) {
        lower
    } else {
        upper
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn ms(value: i64) -> Time {
        Time::new(value, 1000)
    }
    fn holds(delays: &[i64]) -> Timeline {
        let mut end = ZERO;
        let pts = delays
            .iter()
            .map(|&v| {
                let old = end;
                end += ms(v);
                old
            })
            .collect();
        Timeline::new(pts, end).unwrap()
    }
    fn expect(plan: &Plan, indices: &[usize], milliseconds: &[i64]) {
        assert_eq!(
            plan.frames.iter().map(|f| f.index).collect::<Vec<_>>(),
            indices
        );
        assert_eq!(
            plan.frames
                .iter()
                .map(|f| f.end - f.start)
                .collect::<Vec<_>>(),
            milliseconds.iter().map(|&v| ms(v)).collect::<Vec<_>>()
        );
        for &f in &plan.frames {
            assert_eq!(plan.frame_at(f.start), f);
        }
    }

    #[test]
    fn exact_holds_custom_rate_and_ping_pong() {
        let source = holds(&[30, 110, 50, 70]);
        for format in ["gif", "apng", "mp4"] {
            expect(
                &Plan::new(&source, ZERO, ms(260), None, true, format).unwrap(),
                &[0, 1, 2, 3, 2, 1],
                &[30, 110, 50, 70, 50, 110],
            );
            expect(
                &Plan::new(&source, ms(20), ms(205), None, false, format).unwrap(),
                &[0, 1, 2, 3],
                &[10, 110, 50, if format == "gif" { 40 } else { 35 }],
            );
            expect(
                &Plan::new(
                    &source,
                    ZERO,
                    ms(260),
                    Some(Time::from_integer(10)),
                    false,
                    format,
                )
                .unwrap(),
                &[0, 1, 3],
                &[100, 100, 60],
            );
        }
        let source = holds(&[100; 4]);
        expect(
            &Plan::new(&source, ms(30), ms(250), None, false, "apng").unwrap(),
            &[0, 1, 2],
            &[70, 100, 80],
        );
        expect(
            &Plan::new(
                &source,
                ms(30),
                ms(250),
                Some(Time::from_integer(10)),
                false,
                "apng",
            )
            .unwrap(),
            &[0, 1, 2],
            &[100, 100, 50],
        );
    }

    #[test]
    fn gif_cumulative_rounding_and_long_holds() {
        let source = holds(&[14, 13, 14, 14]);
        expect(
            &Plan::new(&source, ZERO, ms(55), None, false, "gif").unwrap(),
            &[0, 1, 2, 3],
            &[10, 20, 10, 20],
        );
        let source = holds(&[700000]);
        expect(
            &Plan::new(&source, ZERO, ms(700000), None, false, "gif").unwrap(),
            &[0, 0],
            &[655350, 44650],
        );
        let source = holds(&[2, 1]);
        expect(
            &Plan::new(&source, ZERO, ms(3), None, false, "gif").unwrap(),
            &[1],
            &[10],
        );
    }

    #[test]
    fn apng_delay_keeps_the_nearest_long_hold() {
        let close = Time::new(65_535_000_001, 64_000_000);
        assert_eq!(apng_delay(close), Time::new(65_535, 64));
        assert_eq!(apng_delay(Time::new(1, 200_000)), Time::new(1, 65_535));
    }

    #[test]
    fn fractional_fps_ping_pong_has_no_accumulated_drift() {
        let source = holds(&[10_000]);
        let rate = Time::new(119_999_999_999, 1_000_000_000);
        let plan = Plan::new(&source, ZERO, source.end, Some(rate), true, "mp4").unwrap();
        let expected = 10_000_000_000 + ticks(Time::new(1198 * rate.denom(), *rate.numer()), NANO);
        assert_eq!(plan.frames.len(), 2398);
        assert!(ticks(plan.duration(), NANO).abs_diff(expected) <= 1);
        assert!(plan.frames.windows(2).all(|p| p[0].end == p[1].start));
    }

    #[test]
    fn mp4_keeps_the_exact_clock_at_the_largest_safe_hold() {
        let source = Timeline::from_ticks(
            &[0, 500_000, 500_001],
            500_001 + MAX_MP4_TICKS,
            Time::new(1, 1_000_000),
        )
        .unwrap();
        let plan = Plan::new(&source, ZERO, source.end, None, false, "mp4").unwrap();
        assert_eq!(plan.timescale(), 1_000_000);
    }

    #[test]
    fn source_ticks_and_cfr_padding() {
        let source = Timeline::from_ticks(&[5, 1006, 2007], 3008, Time::new(1, 30000)).unwrap();
        let native = Plan::new(&source, ZERO, source.end, None, false, "mp4").unwrap();
        assert_eq!(native.timescale(), 30000);
        assert_eq!(ticks(native.duration(), 30000), 3003);
        let clipped = Plan::new(
            &source,
            ZERO,
            ms(80),
            Some(Time::new(30000, 1001)),
            false,
            "mp4",
        )
        .unwrap();
        assert_eq!(clipped.frames, native.frames);
        let cancelled = AtomicBool::new(true);
        assert!(
            Plan::new_cancellable(&source, ZERO, source.end, None, false, "mp4", &cancelled)
                .is_err()
        );
        assert!(Timeline::new(vec![ZERO, ZERO], ms(1)).is_err());
        assert!(Plan::new(&source, source.end, ms(1), None, false, "mp4").is_err());
    }
}
