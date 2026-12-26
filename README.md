<p align="center">
  <img src="assets/ashenmere.png" width="100" alt="Ashenmere ASCII logo">
</p>

<h1 align="center">Ashenmere ASCII</h1>

<p align="center">
  <em>Turn images, animations and video into ASCII art on Windows.</em>
</p>

<p align="center">
  <a href="CHANGELOG.md"><img src="assets/version-badge.svg" alt="Version v0.1.1"></a>
  <a href="#download"><img src="assets/windows-badge.svg" alt="Windows x64"></a>
  <a href="LICENSE"><img src="assets/license-badge.svg" alt="Original code licensed under GPL-3.0-or-later"></a>
</p>

<p align="center">
  <a href="#download">Download</a> ·
  <a href="#use">Quick start</a> ·
  <a href="packaging/windows/quickstart.txt">Guide</a> ·
  <a href="CHANGELOG.md">Changelog</a> ·
  <a href="CONTRIBUTING.md">Contributing</a>
</p>

<p align="center">
  <a href="assets/screenshots/editor.png"><img src="assets/screenshots/editor.png" width="100%" alt="Ashenmere comparing a photograph of Earth with its 108-column ASCII rendering"></a>
  <br>
  <em>Compare view · 108 columns · <a href="https://eol.jsc.nasa.gov/SearchPhotos/photo.pl?frame=2383&amp;mission=AS08&amp;roll=14">Apollo 8, NASA</a></em>
</p>

## Download

Use **Windows 10 or 11 x64** with Consolas Regular. The editor runs offline
without an installer, administrator access or a separate runtime.

1. Get [the portable ZIP](https://github.com/apextalyn/ashenmere-ascii/releases/download/v0.1.1/ashenmere-ascii_0.1.1_windows-x64.zip) from [GitHub Releases](https://github.com/apextalyn/ashenmere-ascii/releases/tag/v0.1.1).
2. Extract the entire ZIP into a writable folder and run **Ashenmere ASCII.exe**.

To update, extract the new version into a separate folder. Keep projects
and their media together.

## Use

1. Drop a file into the editor. Choose **Compare** to see the original and the ASCII preview side by side.
2. Adjust **Columns**, the character set and colors. Use **Crop** to frame the subject.
3. For motion, choose a clip and frame rate in **Output**. **Source** keeps the original timing for MP4.
4. Choose **Export** or press **Ctrl+E**. **Ctrl+Shift+C** copies the current frame as text.

| Open | Export |
| --- | --- |
| PNG, JPEG, BMP, WebP or GIF stills | PNG or UTF-8 TXT |
| GIF, APNG or animated WebP | GIF, APNG, MP4, PNG or TXT |
| MP4, MOV, MKV, WebM or AVI video | MP4, GIF, APNG, PNG or TXT |

MP4 uses H.264 with optional AAC audio. Input support depends on the codecs
inside the file. The CPU works on its own. Direct3D 11 rendering and NVIDIA
NVENC encoding are optional and can be selected independently.

[Keyboard shortcuts and command line](packaging/windows/quickstart.txt) ·
[Build and test](CONTRIBUTING.md) ·
[Matching source ZIP](https://github.com/apextalyn/ashenmere-ascii/releases/download/v0.1.1/ashenmere-ascii_0.1.1_source.zip)

## License

[GPL-3.0-or-later](LICENSE) for the original code · GPLv3 for the combined
Windows executable · Maintained by [apextalyn](https://github.com/apextalyn).

Press **F1** for **About / Licenses**, or read the [notices and credits](NOTICE.md).
Codec patent clearance for distribution remains unresolved.

CompuServe Incorporated owns the copyright in the Graphics Interchange
Format and the GIF service mark.
