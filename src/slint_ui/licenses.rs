// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

//! Read the adjacent LICENSES.txt only on request. Lay out one component at a time.
use super::{Editor, LicenseBook};
use slint::{ComponentHandle, SharedString, VecModel, language::StandardListViewItem};
use std::{cell::RefCell, fs::File, io::Read, rc::Rc};

const HEADER: &str = concat!(
    "Ashenmere ASCII ",
    env!("CARGO_PKG_VERSION"),
    " | Licenses and notices\n"
);
const END: &str = "\n\nEnd of licenses and notices.\n";

#[derive(Default)]
struct Book {
    components: Vec<(String, String)>,
    texts: Vec<String>,
}

impl Book {
    fn load() -> Option<Self> {
        let path = std::env::current_exe().ok()?.with_file_name("LICENSES.txt");
        let file = File::open(path).ok()?.take(8 * 1024 * 1024);
        Self::parse(&std::io::read_to_string(file).ok()?)
    }

    fn parse(data: &str) -> Option<Self> {
        if !data.starts_with(HEADER) {
            return None;
        }
        let mut book = Self::default();
        for entry in data.strip_suffix(END)?.split("\n\n=== ").skip(1) {
            let (title, body) = entry.split_once(" ===\n")?;
            if let Some(number) = title.strip_prefix("Text ") {
                if number.parse::<usize>().ok()? != book.texts.len() + 1 {
                    return None;
                }
                book.texts.push(body.into());
            } else {
                book.components.push((title.into(), body.into()));
            }
        }
        if book.texts.first()? != include_str!("../../LICENSE") || book.components.is_empty() {
            return None;
        }
        Some(book)
    }

    fn read(&self, selected: &str) -> Option<String> {
        let (_, info) = self.components.iter().find(|(name, _)| name == selected)?;
        let mut page = String::new();
        for line in info.lines() {
            if let Some(link) = line.strip_prefix('[') {
                let (number, path) = link.split_once("] ")?;
                let body = self
                    .texts
                    .get(number.parse::<usize>().ok()?.checked_sub(1)?)?;
                // Do not let a modified index expand a small file into an unbounded page.
                if page.len() + body.len() > 1024 * 1024 {
                    return None;
                }
                page.push_str(&format!("\n{path}\n\n{body}\n"));
            } else {
                page.push_str(line);
                page.push('\n');
            }
        }
        Some(page.trim_matches('\n').into())
    }
}

pub(super) fn install(ui: &Editor) {
    let reader = ui.global::<LicenseBook>();
    let book = Rc::new(RefCell::new(Book::default()));
    let data = book.clone();
    reader.on_open(move || match Book::load() {
        Some(loaded) => {
            data.replace(loaded);
            SharedString::default()
        }
        None => "Cannot read LICENSES.txt. Extract both files from the same ZIP.".into(),
    });
    let data = book.clone();
    reader.on_components(move |query| {
        let query = query.trim().to_ascii_lowercase();
        let names = data
            .borrow()
            .components
            .iter()
            .filter(|(name, _)| name.to_ascii_lowercase().contains(&query))
            .map(|(name, _)| StandardListViewItem::from(name.as_str()))
            .collect::<Vec<_>>();
        Rc::new(VecModel::from(names)).into()
    });
    reader.on_content(move |name| {
        book.borrow()
            .read(&name)
            .unwrap_or_else(|| "Invalid entry in LICENSES.txt.".into())
            .into()
    });
}

#[test]
fn shared_licenses_are_read_by_component() {
    let file = format!(
        "{HEADER}\n=== First ===\n[001] LICENSE\n\n=== Second ===\nAuthor ©\n[001] COPYING\n\n=== Text 001 ===\n{}{END}",
        include_str!("../../LICENSE")
    );
    let book = Book::parse(&file).unwrap();
    assert!(book.read("First").unwrap().starts_with("LICENSE\n\n"));
    assert!(
        book.read("Second")
            .unwrap()
            .starts_with("Author ©\n\nCOPYING\n\n")
    );
    assert!(!book.read("Second").unwrap().contains("First"));
    assert!(Book::parse(file.trim_end()).is_none());
    assert!(Book::parse(&file.replace("Text 001", "Text 000")).is_none());
    assert!(
        Book::parse(&file.replace("[001]", "[000]"))
            .unwrap()
            .read("First")
            .is_none()
    );
}
