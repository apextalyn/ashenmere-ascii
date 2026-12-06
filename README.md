<p align="center">
  <img src="src/ashenmere_ascii/assets/ashenmere.svg" width="88" alt="Ashenmere ASCII logo">
</p>

<h1 align="center">Ashenmere ASCII</h1>

<p align="center">Convert images, GIFs, and video to ASCII art locally on Windows and Linux x86_64.</p>

<p align="center">
  Run from source on <a href="#run-from-source-on-windows">Windows</a> or <a href="#run-from-source-on-linux">Linux</a> ·
  <a href="CONTRIBUTING.md">Contributing</a> ·
  <a href="https://github.com/apextalyn/ashenmere-ascii/issues">Report a bug</a> ·
  <a href="#license">License</a>
</p>

<p align="center">
  <img src="docs/screenshots/blue-marble-compare.png" width="760" alt="The Blue Marble in Ashenmere’s Compare view, with the original photograph on the left and colored ASCII on the right">
</p>
<p align="center">
  <img src="docs/screenshots/blue-marble-detail.png" width="360" alt="Detail from the exported ASCII PNG at its original pixel size">
  <br>
  <em>Original and ASCII side by side, with a 1:1 crop of the exported PNG below. Photograph by the Apollo 17 crew, courtesy of <a href="https://science.nasa.gov/resource/the-blue-marble/">NASA Johnson Space Center</a>.</em>
</p>

- **Tune the ASCII in a live preview.** Adjust characters, color, crop, and canvas while comparing with the original. Auto (sharp) sizes the output to the character grid.
- **Export stills and motion.** Copy a frame as text or export PNG, TXT, GIF, APNG, or MP4. MP4 can keep source audio and supports constant or verified variable frame timing.
- **Pick up where you left off.** Save your settings and export format in a project. Keep the original media at its saved path to reopen it.

## ASCII in motion

<p align="center">
  <img src="docs/screenshots/orbit-ascii.gif" width="560" alt="A gold ringed planet, blue rings, and an orbiting moon rendered in colored ASCII characters">
  <br>
  <em>Orbit, a 2.4-second GIF exported by Ashenmere ASCII from an original procedural animation by apextalyn. <a href="NOTICE.md">Attribution and license</a>.</em>
</p>

Run from the source ZIP or a Git checkout. Prebuilt binaries are currently unavailable. The first launch needs internet access to install the pinned Python dependencies. After setup, conversion runs offline and your media stays on your computer.

## Run from source on Windows

1. Install standard x64 [CPython](https://www.python.org/downloads/windows/) 3.12–3.15 with pip and the `py` command.
2. [Download the source ZIP](https://github.com/apextalyn/ashenmere-ascii/archive/refs/heads/main.zip) and extract it.
3. Open the extracted folder and double-click `START.bat`.

If you already use Git, you can clone the repository instead.

```powershell
git clone https://github.com/apextalyn/ashenmere-ascii.git
cd ashenmere-ascii
.\START.bat
```

## Run from source on Linux

Use x86_64 Linux with glibc 2.34+, Bash, CPython 3.12–3.15 with `venv` and pip, and a Wayland or X11 desktop. Install the Qt runtime libraries and a monospaced font. Example for Debian 13 or Ubuntu 24.04:

```bash
sudo apt install python3-venv fonts-dejavu libegl1 libgl1 libglib2.0-0t64 \
  libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0 libsm6 \
  libwayland-client0 libwayland-cursor0 libwayland-egl1
```

Extract the [source ZIP](https://github.com/apextalyn/ashenmere-ascii/archive/refs/heads/main.zip) or clone the repository with Git. Open a terminal in the source folder and run `bash START.sh`.

For a first video export, try a short range at 720p. Export time depends on the clip length, frame rate, canvas size, and encoder. MP4 can use hardware H.264 encoding when a compatible encoder is available.

<p align="center">
  <img src="docs/screenshots/startup-workspace.png" width="560" alt="Ashenmere ASCII at startup, with an animated ASCII ring in the empty preview">
</p>

## License

Created by [apextalyn](https://github.com/apextalyn). Original code is licensed under [GPL-3.0-or-later](LICENSE). Original artwork, screenshots, and documentation are licensed under [CC BY 4.0](LICENSES/CC-BY-4.0.txt). See the [copyright notice](NOTICE.md) and [third-party notices](THIRD-PARTY-NOTICES.md) for attribution and upstream terms.
