# Changelog

## [v0.1.3](https://github.com/apextalyn/ashenmere-ascii/releases/tag/v0.1.3) · 2026-12-28

### What's changed

- The new title bar brings file actions and window controls together. A live ASCII landscape fills the empty canvas and stops when you open media or minimize the editor.
- The logo stays sharp at different scales. Updated spacing, keyboard focus and compact controls make the editor easier to use in smaller windows.
- The portable ZIP contains just **Ashenmere ASCII.exe** and **LICENSES.txt**. Press **F1** and choose **Components** to find licenses and credits offline.

### Known limitations

- Tested on Windows 11 x64. Windows 10 x64 is unverified.
- Codec patent clearance for distribution remains unresolved.

### Install and update

Requires **Windows x64** and **Consolas Regular**.

- **Install** — Extract both files from the [Windows x64 ZIP](https://github.com/apextalyn/ashenmere-ascii/releases/download/v0.1.3/ashenmere-ascii_0.1.3_windows-x64.zip) into the same writable folder and run **Ashenmere ASCII.exe**.
- **Update** — Close the editor and extract the ZIP into a new folder. Keep your JSON projects and media together.
- **Source code** — Both GitHub archives for this release include the matching sources, dependencies, patches and [build instructions](https://github.com/apextalyn/ashenmere-ascii/blob/v0.1.3/CONTRIBUTING.md#rebuild-from-a-release). Download [zip](https://github.com/apextalyn/ashenmere-ascii/archive/refs/tags/v0.1.3.zip) or [tar.gz](https://github.com/apextalyn/ashenmere-ascii/archive/refs/tags/v0.1.3.tar.gz).

## [v0.1.2](https://github.com/apextalyn/ashenmere-ascii/releases/tag/v0.1.2) · 2026-12-27

### What's changed

- With **FPS** set to **Source**, MP4 exports now preserve long frames after precise trims. In v0.1.1, the export could fail or report success even if the clip was too short.
- The [editor guide](https://github.com/apextalyn/ashenmere-ascii/blob/v0.1.2/docs/guide.md) covers trimming, audio, hardware acceleration and the settings behind the new ASCII gallery.

### Known limitations

- Tested on Windows 11 x64. Windows 10 x64 is unverified.
- Codec patent clearance for distribution remains unresolved.

### Install and update

Requires **Windows x64** and **Consolas Regular**. The portable ASCII art editor runs offline without an installer or additional downloads.

- **Install** — Extract the [v0.1.2 Windows x64 ZIP](https://github.com/apextalyn/ashenmere-ascii/releases/download/v0.1.2/ashenmere-ascii_0.1.2_windows-x64.zip) into a writable folder and run **Ashenmere ASCII.exe**.
- **Update** — Close the editor and extract the new ZIP into a separate folder. Keep your JSON projects and media together.
- **Source code** — Download the [v0.1.2 source ZIP](https://github.com/apextalyn/ashenmere-ascii/releases/download/v0.1.2/ashenmere-ascii_0.1.2_source.zip) for the matching sources and build instructions.

If an earlier MP4 came out too short, reopen the original project and export it again with **FPS** set to **Source**.

Press **F1** to read the license and notices offline.

## [v0.1.1](https://github.com/apextalyn/ashenmere-ascii/releases/tag/v0.1.1) · 2026-12-27

### What's changed

- The Rust editor replaces the earlier Python runtime.
- **Compare** shows the original image, animation or video beside the ASCII preview as you adjust the crop, character set, colors and detail.
- You can play and trim clips, preserve variable frame timing and export H.264 video with optional AAC audio.
- The editor copies ASCII text to the clipboard and exports TXT, PNG, GIF, APNG and MP4. Canceling an export keeps the previous file intact.
- JSON projects save settings and exact timing. Earlier projects still open.
- CPU and Direct3D 11 rendering both work with x264 and NVIDIA NVENC encoding. The editor falls back to software if acceleration fails.

### Known limitations

- With **FPS** set to **Source**, MP4 export can fail after a precise trim of a long frame or report success even if the clip is too short. Use a [fixed frame rate](https://github.com/apextalyn/ashenmere-ascii/blob/main/docs/guide.md#clips-and-audio) such as 30 FPS and check the new file before replacing an earlier export.
- Tested on Windows 11 x64. Windows 10 x64 is unverified.
- Codec patent clearance for distribution remains unresolved.

### Install and update

Requires **Windows x64** and **Consolas Regular**. The portable ASCII art editor runs offline without an installer or additional downloads.

- **Install** — Extract the [v0.1.1 Windows x64 ZIP](https://github.com/apextalyn/ashenmere-ascii/releases/download/v0.1.1/ashenmere-ascii_0.1.1_windows-x64.zip) into a writable folder and run **Ashenmere ASCII.exe**.
- **Update** — Close the editor and extract the new ZIP into a separate folder. Keep your JSON projects and media together.
- **Source code** — Download the [v0.1.1 source ZIP](https://github.com/apextalyn/ashenmere-ascii/releases/download/v0.1.1/ashenmere-ascii_0.1.1_source.zip) for the matching sources and build instructions.

Press **F1** to read the license and notices offline.
