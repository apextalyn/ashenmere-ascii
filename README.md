<p align="center">
  <img src="src/ashenmere_ascii/assets/ashenmere.svg" width="88" alt="Ashenmere ASCII logo">
</p>

<h1 align="center">Ashenmere ASCII</h1>

<p align="center"><em>Every frame, a thousand characters.</em></p>

<p align="center">Convert images, GIFs, and video to ASCII art locally on Windows and Linux x86_64.</p>

<p align="center">
  <a href="https://github.com/apextalyn/ashenmere-ascii/actions/workflows/windows.yml"><img src="https://img.shields.io/github/actions/workflow/status/apextalyn/ashenmere-ascii/windows.yml?branch=main&amp;event=push&amp;label=Windows%20CI&amp;style=flat-square" alt="Windows CI on main"></a>
  <a href="https://github.com/apextalyn/ashenmere-ascii/actions/workflows/linux.yml"><img src="https://img.shields.io/github/actions/workflow/status/apextalyn/ashenmere-ascii/linux.yml?branch=main&amp;event=push&amp;label=Linux%20CI&amp;style=flat-square" alt="Linux CI on main"></a>
  <a href="#install"><img src="https://img.shields.io/badge/Python-3.12%E2%80%933.15-386b62?style=flat-square" alt="Python 3.12 through 3.15"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/Code%20license-GPL--3.0--or--later-596274?style=flat-square" alt="Code license GPL-3.0-or-later"></a>
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#use">Use</a> ·
  <a href="CHANGELOG.md">Changelog</a> ·
  <a href="CONTRIBUTING.md">Contributing</a> ·
  <a href="#license">License</a>
</p>

<p align="center">
  <img src="docs/screenshots/blue-marble-compare.png" width="800" alt="The Blue Marble in Ashenmere’s Compare view, with the original photograph on the left and colored ASCII on the right">
  <br>
  <em>The Blue Marble by the Apollo 17 crew, courtesy of <a href="https://science.nasa.gov/resource/the-blue-marble/">NASA Johnson Space Center</a>.</em>
</p>

Compare the original and ASCII side by side as you adjust characters, color, and crop in the live preview. All conversion runs on your computer. [See the Phase animation exported as ASCII](docs/screenshots/phase-ascii.gif).

## Install

Run from the source ZIP or a Git checkout. Prebuilt binaries are currently unavailable. The first launch needs internet access to install the pinned Python dependencies. After setup, the app runs offline.

### Run from source on Windows

1. Install standard x64 [CPython](https://www.python.org/downloads/windows/) 3.12–3.15 with pip and the `py` command.
2. [Download the source ZIP](https://github.com/apextalyn/ashenmere-ascii/archive/refs/heads/main.zip) and extract it.
3. Open the extracted folder and double-click `START.bat`.

If you already use Git, you can clone the repository instead.

```powershell
git clone https://github.com/apextalyn/ashenmere-ascii.git
cd ashenmere-ascii
.\START.bat
```

### Run from source on Linux

Use x86_64 Linux with glibc 2.34+, Bash, CPython 3.12–3.15 with `venv` and pip, and a Wayland or X11 desktop. Install the Qt runtime libraries and a monospaced font. Example for Debian 13 or Ubuntu 24.04:

```bash
sudo apt install python3-venv fonts-dejavu libegl1 libgl1 libglib2.0-0t64 \
  libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0 libsm6 \
  libwayland-client0 libwayland-cursor0 libwayland-egl1
```

Extract the [source ZIP](https://github.com/apextalyn/ashenmere-ascii/archive/refs/heads/main.zip) or clone the repository with Git. Open a terminal in the source folder and run `bash START.sh`.

## Use

1. Select **Open media** and choose an image, GIF, or video.
2. Switch to **Compare** to view the original beside the ASCII result. Adjust the character set, color, and crop in the live preview.
3. Select **Export** and choose PNG, TXT, GIF, APNG, or MP4. MP4 can retain source audio and constant or verified variable frame timing.

Save a project to reopen your settings and export format later. The project keeps a path to the source file, so keep that file available.

## Development

[Contributing and tests](CONTRIBUTING.md)

## License

Original code is licensed under [GPL-3.0-or-later](LICENSE). Original artwork, screenshots, and documentation are licensed under [CC BY 4.0](LICENSES/CC-BY-4.0.txt).

Created by [apextalyn](https://github.com/apextalyn). See the [copyright notice](NOTICE.md) and [third-party notices](THIRD-PARTY-NOTICES.md) for attribution and upstream terms.
