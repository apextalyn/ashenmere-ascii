# Ashenmere ASCII

One Cargo package builds a portable Windows x64 ASCII art editor. Start with
[the project overview](README.md) and [the code map](CONTRIBUTING.md#code-map).

- Use English for the UI, code and documentation. [Cargo.toml](Cargo.toml) owns the version. Keep the original code under GPL-3.0-or-later and the combined EXE under GPLv3.
- Use the [pinned Windows toolchain](CONTRIBUTING.md#build-and-test). In a prepared checkout, run `pwsh -NoProfile -File packaging/windows/build.ps1` or the [focused checks](CONTRIBUTING.md#focused-checks).
- Keep temporary files and build evidence under `.runtime/`. Reserve `dist/` for the final portable ZIP. Use `tools.run_capped` with timeouts. Run heavy jobs sequentially. Limit ordinary jobs to 8 GiB and heavy measurements to 16 GiB. Stop at 85% host RAM use and watch disk space and GPU memory.
- Keep the Slint UI responsive. Media operations belong on the cancellable worker. Preserve precise timing, unknown project fields, safe output replacement, CPU fallback and independent renderer and encoder selection.
- Keep Natural Calibrated, Auto (sharp) and [render fixtures](tests/fixtures/README.md) stable. Inspect skipped tests. Check UI changes on the extracted ZIP with `tools/check_editor.ps1`.
- Keep [PATENTS](PATENTS) at the source root. Preserve all [notices](NOTICE.md), deduplicate byte-identical texts and keep them readable offline.
- Manually upload one portable ZIP per release with exactly `Ashenmere ASCII.exe` and `LICENSES.txt`.
- Write release changes once in [CHANGELOG.md](CHANGELOG.md). Use the generated GitHub notes from the [release checks](CONTRIBUTING.md#prepare-a-release).
- Ship the verified FFmpeg configuration. Tag a separate child of the reviewed `main` commit with the complete corresponding sources for both automatic GitHub archives. Keep vendored inputs out of `main`.
- Keep publication separate from local builds. Never remove or rewrite published immutable releases or their tags. No installers, runtime downloads, system changes, third-party signing services, extra hosting or additional assets. Codec patent clearance remains unresolved.
