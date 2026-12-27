<p align="center">
  <img src="assets/readme-logo.svg" width="100" alt="Ashenmere ASCII logo">
</p>

<h1 align="center">Ashenmere ASCII</h1>

<p align="center">
  <em>Turn images, animations and video into ASCII art on Windows.</em>
</p>

<p align="center">
  <a href="https://github.com/apextalyn/ashenmere-ascii/releases/tag/v0.1.1"><img src="assets/release-badge.svg" alt="Release v0.1.1"></a>
  <a href="#download"><img src="assets/windows-badge.svg" alt="Windows x64"></a>
  <a href="LICENSE"><img src="assets/license-badge.svg" alt="Original code licensed under GPL-3.0-or-later"></a>
</p>

<p align="center">
  <a href="#download">Download</a> ·
  <a href="#use">Quick start</a> ·
  <a href="#formats">Formats</a> ·
  <a href="https://github.com/apextalyn/ashenmere-ascii/blob/main/docs/guide.md">Guide</a> ·
  <a href="#development">Development</a>
</p>

<p align="center">
  <a href="assets/screenshots/editor.png"><img src="assets/screenshots/editor.png" width="100%" alt="Ashenmere ASCII showing Earth on the left and a color ASCII rendering on the right"></a>
  <br>
  <em>Compare view · 108 columns · <a href="https://eol.jsc.nasa.gov/SearchPhotos/photo.pl?frame=2383&amp;mission=AS08&amp;roll=14">Apollo 8, NASA</a></em>
</p>

Compare the original with the ASCII preview as you crop the image, change
the character set and adjust the colors. Copy a frame as text, save a PNG
or export a clip with its original timing.

## Download

Requires Windows x64 with **Consolas Regular**. Version 0.1.1 was tested on
**Windows 11 x64**. Windows 10 x64 is unverified. The portable editor runs
offline without an installer, administrator access or a separate runtime.

- **First run** — Download the [v0.1.1 portable ZIP](https://github.com/apextalyn/ashenmere-ascii/releases/download/v0.1.1/ashenmere-ascii_0.1.1_windows-x64.zip),
  extract the entire archive into a writable folder and run **Ashenmere ASCII.exe**.
- **Update** — Extract the new version into a separate folder. You can open
  existing JSON projects with **Open project**.

[Release notes](https://github.com/apextalyn/ashenmere-ascii/releases/tag/v0.1.1) ·
[Quick start bundled with v0.1.1](https://github.com/apextalyn/ashenmere-ascii/blob/v0.1.1/packaging/windows/quickstart.txt) ·
[Changelog](CHANGELOG.md)

## Use

1. Choose **Open media** or drop a local file into the editor. Select **Compare**
   to see the original and the ASCII preview side by side.
2. Use **Crop** to frame the subject. In **Appearance**, adjust **Columns**,
   **Characters** and **Color**.
3. Choose a format in **Output**. For a clip, set **Start** and **Duration**.
   Set **FPS** to **Source** to preserve variable frame timing in MP4.
4. Press **Ctrl+E** to export or **Ctrl+Shift+C** to copy the current frame
   as text. **Ctrl+S** saves the project.

Projects store paths to the original files. To move a project, save the
JSON alongside its media first, then move them together.

### Formats

| Open | Export from the editor |
| --- | --- |
| PNG, JPEG, BMP, WebP or GIF stills | PNG or UTF-8 TXT |
| GIF, APNG or animated WebP | GIF, APNG, MP4, PNG or TXT |
| MP4, MOV, MKV, WebM or AVI video | MP4, GIF, APNG, PNG or TXT |

Video import depends on the codecs in the file. MP4 uses H.264 with optional
AAC audio. **Unmute** affects playback only. Use **Keep source audio** for
MP4 export. **Ping-pong** clips are silent.

The CPU can handle both rendering and encoding. For MP4, you can choose
**Renderer** and **Encoder** independently in **Output**. For example, select
**GPU** for Direct3D 11 rendering and **x264** for software encoding.
**NVENC** requires a compatible NVIDIA GPU.

[Clips and audio](https://github.com/apextalyn/ashenmere-ascii/blob/main/docs/guide.md#clips-and-audio) ·
[Keyboard shortcuts](https://github.com/apextalyn/ashenmere-ascii/blob/main/docs/guide.md#keyboard-shortcuts) ·
[Command line](https://github.com/apextalyn/ashenmere-ascii/blob/main/docs/guide.md#command-line)

## Development

[Contributing](CONTRIBUTING.md) · [Build and test](CONTRIBUTING.md#build-and-test) ·
[Render fixtures](tests/fixtures/README.md) · [Code map](CONTRIBUTING.md#code-map)

To rebuild v0.1.1, use the [matching source ZIP](https://github.com/apextalyn/ashenmere-ascii/releases/download/v0.1.1/ashenmere-ascii_0.1.1_source.zip)
and the [rebuild instructions](CONTRIBUTING.md#rebuild-from-the-matching-source-zip).
GitHub's automatic source archives omit the bundled dependencies.

[Report a bug](https://github.com/apextalyn/ashenmere-ascii/issues) ·
[Report a security issue privately](https://github.com/apextalyn/ashenmere-ascii/blob/main/SECURITY.md)

## License

[GPL-3.0-or-later](LICENSE) for the original code · GPLv3 for the combined
Windows executable · Maintained by [apextalyn](https://github.com/apextalyn).

Press **F1** for **About / Licenses**, or read the [notices and credits](NOTICE.md).
Codec patent clearance for distribution remains unresolved.

CompuServe Incorporated owns the copyright in the Graphics Interchange
Format and the GIF service mark.
