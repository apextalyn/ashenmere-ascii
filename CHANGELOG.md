# Changelog

## [v0.1.1](https://github.com/apextalyn/ashenmere-ascii/releases/tag/v0.1.1) · 2026-12-27

### What's changed

Ashenmere ASCII is a portable ASCII art editor for Windows x64.

- Open an image, animation or video and compare the ASCII preview with the original. Adjust the crop, character set, colors and detail.
- Play and trim clips, keep variable frame timing and export H.264 video with optional AAC audio.
- Copy text or export TXT, PNG, GIF, APNG and MP4. Cancelling an export keeps the previous file intact.
- Save settings and exact timing in JSON projects. Earlier projects still open.
- Choose CPU or Direct3D 11 rendering independently of x264 or NVIDIA NVENC encoding. Software paths remain available if acceleration fails.

### Install and update

Requires Windows x64 with Consolas Regular. Tested on Windows 11 x64.
Windows 10 x64 is unverified.

Extract [`ashenmere-ascii_0.1.1_windows-x64.zip`](https://github.com/apextalyn/ashenmere-ascii/releases/download/v0.1.1/ashenmere-ascii_0.1.1_windows-x64.zip) into a writable folder and
run **Ashenmere ASCII.exe**. No setup or downloads are required. The Rust
editor replaces the earlier Python runtime. If you have an older copy,
extract this build alongside it and keep your projects and media together.

Use [`ashenmere-ascii_0.1.1_source.zip`](https://github.com/apextalyn/ashenmere-ascii/releases/download/v0.1.1/ashenmere-ascii_0.1.1_source.zip) for the matching sources and build
instructions. Press **F1** to read the license and notices offline.

### Known limitation

With **Source** timing, a long frame and a high-precision trim can shorten
an MP4 even when export reports success. Use a [fixed frame rate](https://github.com/apextalyn/ashenmere-ascii/blob/main/docs/guide.md#clips-and-audio)
such as 30 FPS and check the new file before replacing an earlier export.
