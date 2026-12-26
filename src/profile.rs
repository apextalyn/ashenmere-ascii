// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

//! Optional CLI diagnostics. All steps accumulate on the exporting thread.
use std::{cell::RefCell, collections::BTreeMap, sync::LazyLock, time::Instant};

static ENABLED: LazyLock<bool> =
    LazyLock::new(|| std::env::var("ASHEN_PROFILE").as_deref() == Ok("1"));
thread_local! {
    static DATA:RefCell<BTreeMap<&'static str,serde_json::Value>>=const{RefCell::new(BTreeMap::new())};
}

pub(crate) struct Span(&'static str, Option<Instant>);

pub(crate) fn span(key: &'static str) -> Span {
    Span(key, (*ENABLED).then(Instant::now))
}

impl Drop for Span {
    fn drop(&mut self) {
        if let Some(start) = self.1 {
            let elapsed = start.elapsed().as_micros() as u64;
            DATA.with_borrow_mut(|values| {
                let entry = values.entry(self.0).or_default();
                *entry = (elapsed + entry.as_u64().unwrap_or_default()).into();
            });
        }
    }
}

pub(crate) fn note(key: &'static str, value: &str) {
    if *ENABLED {
        DATA.with_borrow_mut(|values| {
            values.insert(key, value.into());
        });
    }
}

pub fn finish() {
    if *ENABLED {
        DATA.with_borrow_mut(|values| {
            eprintln!("ASHEN_PROFILE {}", serde_json::json!(values));
            values.clear();
        });
    }
}
