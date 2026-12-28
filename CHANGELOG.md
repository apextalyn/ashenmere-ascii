# Changelog

## [v0.1.3](https://github.com/apextalyn/ashenmere-ascii/releases/tag/v0.1.3) · 2026-12-28

### Changes

- The new title bar brings file actions and window controls together. A live ASCII landscape fills the empty canvas and stops when you open media or minimize the editor.
- The logo stays sharp at different scales. Updated spacing, keyboard focus and compact controls make the editor easier to use in smaller windows.
- The portable ZIP contains just **Ashenmere ASCII.exe** and **LICENSES.txt**. Press **F1** and choose **Components** to find licenses and credits offline.

### Compatibility

- Tested on Windows 11 x64. Windows 10 x64 is unverified.

### Known limitations

- Codec patent clearance for distribution remains unresolved.

> **Source code** — Both GitHub source archives include the matching sources, dependencies, patches and build instructions.

## [v0.1.2](https://github.com/apextalyn/ashenmere-ascii/releases/tag/v0.1.2) · 2026-12-27

### Changes

- The [editor guide](https://github.com/apextalyn/ashenmere-ascii/blob/v0.1.2/docs/guide.md) covers trimming, audio, hardware acceleration and the settings behind the new ASCII gallery.

### Bugfixes

- With **FPS** set to **Source**, MP4 exports now preserve long frames after precise trims. In v0.1.1, the export could fail or report success even if the clip was too short.
- If an earlier MP4 came out too short, reopen the original project and export it again with **FPS** set to **Source**.

### Compatibility

- The editor runs offline without an installer or additional downloads. Press **F1** for the license and notices.
- Tested on Windows 11 x64. Windows 10 x64 is unverified.

### Known limitations

- Codec patent clearance for distribution remains unresolved.

> **Source code** — Use the separate source ZIP for the matching sources and build instructions. GitHub’s automatic archives omit the local Cargo registry and native sources.

## [v0.1.1](https://github.com/apextalyn/ashenmere-ascii/releases/tag/v0.1.1) · 2026-12-27

### Changes

- The Rust editor replaces the earlier Python runtime.
- **Compare** shows the original image, animation or video beside the ASCII preview as you adjust the crop, character set, colors and detail.
- You can play and trim clips, preserve variable frame timing and export H.264 video with optional AAC audio.
- The editor copies ASCII text to the clipboard and exports TXT, PNG, GIF, APNG and MP4. Canceling an export keeps the previous file intact.
- JSON projects save settings and exact timing. Earlier projects still open.
- CPU and Direct3D 11 rendering both work with x264 and NVIDIA NVENC encoding. The editor falls back to software if acceleration fails.

### Compatibility

- The editor runs offline without an installer or additional downloads. Press **F1** for the license and notices.
- Tested on Windows 11 x64. Windows 10 x64 is unverified.

### Known limitations

- With **FPS** set to **Source**, MP4 export can fail after a precise trim of a long frame or report success even if the clip is too short. Use a [fixed frame rate](https://github.com/apextalyn/ashenmere-ascii/blob/main/docs/guide.md#clips-and-audio) such as 30 FPS and check the new file before replacing an earlier export.
- Codec patent clearance for distribution remains unresolved.

> **Source code** — Use the separate source ZIP for the matching sources and build instructions. GitHub’s automatic archives omit the local Cargo registry and native sources.
