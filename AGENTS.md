# Ashenmere ASCII

One Cargo package builds a portable Windows x64 ASCII art editor. Start with
[the project overview](README.md) and [the code map](CONTRIBUTING.md#code-map).

- Use English for the UI, code and documentation. Cargo.toml owns the version. Keep the original code under GPL-3.0-or-later and the combined EXE under GPLv3.
- Use the pinned Windows toolchain. With a prepared checkout, run `pwsh -NoProfile -File packaging/windows/build.ps1`. See [Contributing](CONTRIBUTING.md) for setup and focused checks.
- Keep generated data under `.runtime/` and the two release ZIPs in `dist/`. Use `tools.run_capped` with timeouts. Run heavy jobs sequentially. Limit ordinary jobs to 8 GiB and heavy measurements to 16 GiB. Stop at 85% host RAM use and watch disk space and GPU memory.
- Keep the Slint UI responsive. Media operations belong on the cancellable worker. Preserve precise timing, unknown project fields, safe output replacement, CPU fallback and independent renderer and encoder selection.
- Keep Natural Calibrated, Auto (sharp) and [render fixtures](tests/fixtures/README.md) stable. Inspect skipped tests. Check UI changes on the extracted ZIP with `tools/check_editor.ps1`.
- Ship the verified FFmpeg configuration, licenses and matching sources. No installer, runtime downloads or system changes. Keep publication separate from local builds. Codec patent clearance remains unresolved.
