// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

//! Project values stay in the original document so compatible extensions survive edits.
use crate::{platform, render::Settings, timing::Time};
use serde_json::{Value, json};
use std::{
    path::{Path, PathBuf},
    sync::atomic::AtomicBool,
};

pub fn number(t: Time) -> f64 {
    *t.numer() as f64 / *t.denom() as f64
}

pub fn parse_time(text: &str) -> Result<Time, String> {
    let message = "Enter a positive number or fraction, for example 30000/1001.";
    let text = text.trim();
    if let Some((n, d)) = text.split_once('/') {
        let n = n.parse::<i64>().map_err(|_| message)?;
        let d = d.parse::<i64>().map_err(|_| message)?;
        if n < 0 || !(1..=1_000_000_000).contains(&d) || n / d > i32::MAX as i64 {
            return Err(message.into());
        }
        return Ok(Time::new(n, d));
    }
    let v = text.parse::<f64>().map_err(|_| message)?;
    if !(0.0..=i32::MAX as f64).contains(&v) {
        return Err(message.into());
    }
    Ok(Time::new((v * 1e9).round() as i64, 1_000_000_000))
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Timing {
    pub fps: Option<Time>,
    pub start: Time,
    pub seconds: Time,
}
impl Timing {
    pub fn fields(fps: &str, start: &str, seconds: &str) -> Result<Self, String> {
        let fps = if fps.trim().eq_ignore_ascii_case("Source") {
            None
        } else {
            Some(parse_time(fps)?)
        };
        let t = Self {
            fps,
            start: parse_time(start)?,
            seconds: parse_time(seconds)?,
        };
        if fps.is_some_and(|r| !(Time::from_integer(1)..=Time::from_integer(120)).contains(&r))
            || !(Time::new(1, 100)..=Time::from_integer(3600)).contains(&t.seconds)
        {
            return Err("Use 1–120 FPS or Source and 0.01–3600 seconds.".into());
        }
        Ok(t)
    }
    pub fn apply(self, s: &mut Settings) {
        s.fps = self.fps.map(number);
        s.start = number(self.start);
        s.seconds = number(self.seconds);
    }
}

pub struct Input {
    pub path: PathBuf,
    pub settings: Settings,
    pub timing: Timing,
    pub canvas: String,
    pub format: String,
    pub project: bool,
    pub legacy: bool,
    raw: Value,
}

fn read(file: &Path) -> Result<Value, String> {
    let mut f = std::fs::File::open(file).map_err(|e| e.to_string())?;
    use std::io::Read;
    let mut bytes = Vec::new();
    (&mut f)
        .take(1_048_577)
        .read_to_end(&mut bytes)
        .map_err(|e| e.to_string())?;
    if bytes.len() > 1_048_576 {
        return Err("Project exceeds 1 MiB.".into());
    }
    let data: Value =
        serde_json::from_slice(&bytes).map_err(|e| format!("Invalid project ({e})"))?;
    if data
        .get("version")
        .is_some_and(|v| !matches!(v.as_u64(), Some(1 | 2)))
    {
        return Err("Unsupported project version. The original file was left intact.".into());
    }
    if !data["settings"].is_object() || data.get("timing_exact").is_some_and(|v| !v.is_object()) {
        return Err("Expected Ashenmere project settings.".into());
    }
    Ok(data)
}

fn directory(path: &Path) -> Result<PathBuf, String> {
    std::path::absolute(path)
        .map_err(|e| e.to_string())?
        .parent()
        .ok_or("Missing project folder.")?
        .canonicalize()
        .map_err(|e| e.to_string())
}

fn portable_root(folder: &Path) -> PathBuf {
    std::env::current_exe()
        .ok()
        .and_then(|p| p.parent()?.canonicalize().ok())
        .filter(|root| folder.starts_with(root))
        .unwrap_or_else(|| folder.to_owned())
}

fn local_path(path: &Path) -> Result<PathBuf, String> {
    let s = path.to_str().ok_or("Invalid Unicode media name.")?;
    let s = s.strip_prefix(r"\\?\").unwrap_or(s);
    if s.is_empty()
        || s.replace('\\', "/").starts_with("//")
        || s.starts_with(r"UNC\")
        || s.chars().any(|c| c.is_control())
    {
        return Err("Choose a local media file.".into());
    }
    Ok(PathBuf::from(s))
}

impl Input {
    pub fn open(path: &Path) -> Result<Self, String> {
        let path = local_path(path)?;
        if !path
            .extension()
            .is_some_and(|e| e.eq_ignore_ascii_case("json"))
        {
            return Ok(Self {
                path,
                settings: Settings::default(),
                timing: Timing::fields("24", "0", "5")?,
                canvas: "Auto (sharp)".into(),
                format: String::new(),
                project: false,
                legacy: false,
                raw: json!({"settings":{}}),
            });
        }
        let raw = read(&path)?;
        let mut values = raw["settings"].clone();
        for field in ["keep_audio", "hardware_encode", "transparent", "invert"] {
            match values[field].as_f64() {
                Some(0.) => values[field] = false.into(),
                Some(1.) => values[field] = true.into(),
                _ => {}
            }
        }
        for field in ["width", "height", "columns", "luminance"] {
            if let Some(n) = values[field].as_f64()
                && n >= 0.
                && n.fract() == 0.
            {
                values[field] = (n as u64).into()
            }
        }
        let time = |name: &str, default: &str| -> Result<String, String> {
            if let Some(t) = raw["timing_exact"].get(name).or_else(|| values.get(name)) {
                if let Some(s) = t.as_str() {
                    return Ok(s.to_owned());
                }
                if t.is_number() {
                    return Ok(t.to_string());
                }
                if name == "fps" && t.is_null() {
                    return Ok("Source".into());
                }
                return Err(format!("Invalid {name}."));
            }
            Ok(default.to_owned())
        };
        let fps = if raw["use_source_fps"] == true {
            "Source".to_owned()
        } else {
            time("fps", "24")?
        };
        let timing = Timing::fields(&fps, &time("start", "0")?, &time("seconds", "5")?)?;
        for key in ["fps", "start", "seconds"] {
            values.as_object_mut().unwrap().remove(key);
        }
        let mut settings: Settings = serde_json::from_value(values)
            .map_err(|e| format!("Invalid project settings ({e})"))?;
        if !settings.font.is_empty() && !settings.font.eq_ignore_ascii_case("consola.ttf") {
            return Err("The project requests a font other than Windows Consolas.".into());
        }
        timing.apply(&mut settings);
        settings.validate()?;
        let source = raw["source"]
            .as_str()
            .filter(|s| !s.is_empty())
            .ok_or("Missing project source.")?;
        let folder = directory(&path)?;
        let media = if let Some(hint) = raw.get("portable_source") {
            let hint = Path::new(hint.as_str().ok_or("Invalid portable source.")?);
            if hint.as_os_str().is_empty()
                || hint.components().any(|c| {
                    matches!(
                        c,
                        std::path::Component::RootDir | std::path::Component::Prefix(_)
                    )
                })
            {
                return Err("Expected a relative portable source.".into());
            }
            let target = folder
                .join(hint)
                .canonicalize()
                .map_err(|e| e.to_string())?;
            if !target.starts_with(portable_root(&folder)) {
                return Err("Portable media is outside the project folder.".into());
            }
            target
        } else {
            folder.join(local_path(Path::new(source))?)
        };
        let mut canvas = raw["canvas"].as_str().unwrap_or("Custom");
        if crate::still::canvas(&mut settings.clone(), canvas, (1, 1)).is_err() {
            canvas = "Custom"
        }
        Ok(Self {
            path: local_path(&media)?,
            settings,
            timing,
            canvas: canvas.into(),
            format: raw["export_format"].as_str().unwrap_or("").into(),
            project: true,
            legacy: raw.get("timing_exact").is_none(),
            raw,
        })
    }

    pub fn save(
        &self,
        path: &Path,
        settings: &Settings,
        timing: Timing,
        output: (&str, &str),
        source_rate: Time,
        cancel: &AtomicBool,
    ) -> Result<(), String> {
        if !path
            .extension()
            .is_some_and(|e| e.eq_ignore_ascii_case("json"))
        {
            return Err("Use a .json project filename.".into());
        }
        platform::write_cancellable(&self.path, path, cancel, |draft| {
            // Validate while the destination is reserved. A settings object alone
            // is common in unrelated JSON files and cannot authorize replacement.
            if path.try_exists().map_err(|e| e.to_string())? {
                Self::open(path).map_err(|e| format!("Cannot replace this JSON file. {e}"))?;
            }
            let bytes = self.project_bytes(path, settings, timing, output, source_rate)?;
            std::fs::write(draft, bytes).map_err(|e| e.to_string())
        })
    }

    fn project_bytes(
        &self,
        path: &Path,
        settings: &Settings,
        timing: Timing,
        (canvas, format): (&str, &str),
        source_rate: Time,
    ) -> Result<Vec<u8>, String> {
        let folder = directory(path)?;
        let root = portable_root(&folder);
        let source = self.path.canonicalize().map_err(|e| e.to_string())?;
        let mut data = self.raw.clone();
        let mut values = settings.clone();
        timing.apply(&mut values);
        values.validate()?;
        let fps = timing
            .fps
            .unwrap_or(source_rate.clamp(Time::from_integer(1), Time::from_integer(120)));
        values.fps = Some(number(fps));
        data["version"] = 2.into();
        data["kind"] = "Media".into();
        data["source"] = json!(local_path(&source)?);
        data.as_object_mut().unwrap().remove("portable_source");
        if source.starts_with(&root) {
            let mut ancestor = folder.as_path();
            let mut hint = PathBuf::new();
            while !source.starts_with(ancestor) {
                hint.push("..");
                ancestor = ancestor.parent().ok_or("Invalid portable path.")?;
            }
            hint.push(source.strip_prefix(ancestor).unwrap());
            data["portable_source"] = hint.to_string_lossy().replace('\\', "/").into()
        }
        data["settings"]
            .as_object_mut()
            .unwrap()
            .extend(json!(values).as_object().unwrap().clone());
        data["use_source_fps"] = timing.fps.is_none().into();
        for (k, v) in [
            ("fps", fps),
            ("seconds", timing.seconds),
            ("start", timing.start),
        ] {
            data["timing_exact"][k] = v.to_string().into();
        }
        data["canvas"] = canvas.into();
        data["export_format"] = format.into();
        let bytes = serde_json::to_vec_pretty(&data).map_err(|e| e.to_string())?;
        if bytes.len() > 1_048_576 {
            return Err("Project exceeds 1 MiB.".into());
        }
        Ok(bytes)
    }
}
