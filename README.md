<p align="center">
  <img src="src/ashenmere_ascii/assets/ashenmere.svg" width="88" alt="Ashenmere ASCII logo">
</p>

<h1 align="center">Ashenmere ASCII</h1>

<p align="center"><em>Every frame, a thousand characters.</em></p>

<p align="center">Convert images, GIFs, and video to ASCII art locally on Windows.</p>

<p align="center">
  <img src="https://img.shields.io/badge/platform-Windows-48484c?style=flat-square&amp;labelColor=242427" alt="Platform: Windows">
  <img src="https://img.shields.io/badge/runtime-Python%203.12%20to%203.15-48484c?style=flat-square&amp;labelColor=242427" alt="Runtime: Python 3.12 to 3.15">
  <img src="https://img.shields.io/badge/code-GPL--3.0--or--later-48484c?style=flat-square&amp;labelColor=242427" alt="Code license: GPL-3.0-or-later">
</p>

<p align="center">
  <a href="#run-from-source-on-windows">Run from source</a> ·
  <a href="docs/screenshots/compare-workspace.png">Compare view</a> ·
  <a href="CONTRIBUTING.md">Contributing</a> ·
  <a href="#license">License</a>
</p>

<p align="center">
  <img src="docs/screenshots/startup-workspace.png" width="760" alt="Ashenmere ASCII at startup, with an animated ASCII ring in the empty preview">
</p>

Adjust the character set, colors, crop, and canvas in a live preview. Switch between Original, ASCII, and Compare. Copy a frame as text or export PNG, TXT, GIF, APNG, and MP4. MP4 supports constant or verified variable frame timing, source audio, and optional hardware H.264 encoding.

<p align="center">
  <img src="docs/screenshots/ascii-workspace.png" width="760" alt="A mountain scene rendered as colored ASCII characters alongside the appearance controls">
</p>

## Download

Prebuilt Windows x64 packages are not published yet (pending review of third-party distribution terms and codec patents). Please [run from source](#run-from-source-on-windows) in the meantime. When available, releases will be published on the [Releases page](https://github.com/apextalyn/ashenmere-ascii/releases). Maintainers: see [Releasing](docs/RELEASING.md).

## Run from source on Windows

Use a standard x64 [CPython](https://www.python.org/downloads/windows/) installation (3.12, 3.13, 3.14, or 3.15) with pip, Tcl/Tk, and the `py` command from the Python install manager or Windows Python Launcher. The first run uses the newest compatible version already installed. Later launches reuse the project's virtual environment. Clone the repository and run the Windows launcher.

```powershell
git clone https://github.com/apextalyn/ashenmere-ascii.git
cd ashenmere-ascii
.\START.bat
```

The first run installs the pinned application dependencies in `.runtime/app`. If you remove the Python installation used to create that environment, rename `.runtime/app` and run `START.bat` again to create a fresh one. Select **Open media** to load a file.

See [Contributing](CONTRIBUTING.md) for tests, GPU diagnostics, and local Windows builds.

## License

Created by [apextalyn](https://github.com/apextalyn). Original code is licensed under [GPL-3.0-or-later](LICENSE). Original artwork, screenshots, and documentation are licensed under [CC BY 4.0](LICENSES/CC-BY-4.0.txt). See the [copyright notice](NOTICE.md) and [third-party notices](THIRD-PARTY-NOTICES.md) for attribution and upstream terms.
