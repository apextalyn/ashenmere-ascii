# Ashenmere ASCII

Turn images, animations and video into ASCII art on Windows.
[Project overview](https://github.com/apextalyn/ashenmere-ascii) ·
[v0.1.3 release notes](https://github.com/apextalyn/ashenmere-ascii/releases/tag/v0.1.3)

[Start](#start) · [Appearance](#appearance) · [Formats and output](#output) ·
[Clips and audio](#clips-and-audio) · [Projects](#projects) ·
[Shortcuts](#keyboard-shortcuts) · [Command line](#command-line)

## Start

The portable editor requires Windows x64 and **Consolas Regular**. It runs
offline without an installer, administrator access or a separate runtime.
Version 0.1.3 was tested on **Windows 11 x64**. Windows 10 x64 is unverified.

1. Download the [portable ZIP](https://github.com/apextalyn/ashenmere-ascii/releases/download/v0.1.3/ashenmere-ascii_0.1.3_windows-x64.zip).
   Extract **Ashenmere ASCII.exe** and **LICENSES.txt** into the same writable folder and run the executable.
2. Select **Open media** or drop a local file into the editor. Large videos
   can take a moment to open while Ashenmere indexes their frames.
3. Switch to **Compare**. The original appears on the left and the ASCII
   preview on the right. Use **Crop** to drag a selection or enter the four
   edges as percentages. Choose **Apply crop** or **Clear crop**.
4. In **Appearance**, adjust **Columns**, **Characters** and **Color**.
   Choose a format in **Output**. For a [clip](#clips-and-audio), set
   **Start (s)** and **Duration (s)**.
5. Press **Ctrl+E** to export or choose **Copy ASCII** (**Ctrl+Shift+C**)
   to copy the current frame as text. Press **Ctrl+S** to [save the project](#projects).

The preview zoom changes only the view. PNG and TXT contain the ASCII
result even when **Original** or **Compare** is selected.

**To update**, close the editor and extract the new ZIP into a separate
folder. If the old folder contains your work, move your
[projects and media](#projects) together and save any exports you need. Use **Open project**
to check that your JSON projects still open before removing the old folder.

## Appearance

To try the grid in the [editor screenshot](../assets/screenshots/editor.png),
choose **Detailed** and set **Columns** to 108. Press **Enter** to apply a
field edit or **Esc** to discard it.

| Control | What to adjust |
| --- | --- |
| **Characters** · **Custom** | Choose a preset or enter a character sequence from sparse to dense. A leading space leaves dark areas blank. Clear **Custom** to return to the preset. |
| **Columns** · **Font ratio** | Use 20–400 columns. More columns show finer detail. A higher font ratio adds rows at the same width. |
| **Luminance** | Raise the threshold to clear faint characters from shadows. |
| **Color** | Keep **Original**, choose a tint or select **Gradient** and set the low and high colors. **Color lift** brightens darker glyphs in **Original** mode. |
| **Brightness** · **Contrast** · **Gamma** | Adjust the tone and the balance of sparse and dense characters. |
| **Saturation** · **Sharpness** · **Invert image** | Adjust color intensity, bring out edges or reverse the tones. |
| **Background** · **Transparent background** | Pick a color or make the area behind the ASCII characters transparent in PNG and APNG. |
| **Framing** | **Contain** keeps the entire crop visible. **Cover** fills the canvas and can trim the edges. |

**Reset settings** restores Natural Calibrated rendering and the
**Auto (sharp)** canvas.

### Gallery

The [gallery](../README.md#highlights) uses
**Gradient** on a `#121116` background.

- [Solar prominence](https://www.nasa.gov/image-article/pretty-prominence/) · NASA/SDO<br>
  **Dense**, 64 columns, `#FF240C` to `#FFF88E`.
- [Saturn](https://science.nasa.gov/image-detail/pia05380-saturn-with-rings-16x9/) · NASA/JPL/Space Science Institute<br>
  **Detailed**, 72 columns, `#BB723D` to `#FEFAD7`.
- [Whirlpool Galaxy](https://science.nasa.gov/image-detail/hubble_the_whirlpool_galaxy_and_companion_galaxy_m51_apr_2005/) · NASA, ESA, S. Beckwith (STScI), and the Hubble Heritage Team (STScI/AURA)<br>
  **Detailed**, 80 columns, `#4140BA` to `#B8FCFF`.

## Output

**Auto (sharp)** sizes the canvas for the crop and character grid.
Choose a preset or **Custom** for specific dimensions. The canvas can be
up to 4,096 pixels on either side and 8,847,360 pixels in total.
If the grid is too large, reduce **Columns**.

| Source | Available output |
| --- | --- |
| PNG, JPEG, BMP, WebP or single-frame GIF | PNG or UTF-8 TXT |
| Animated GIF, APNG or animated WebP | GIF, APNG, MP4, PNG or TXT |
| MP4, MOV, MKV, WebM or AVI | MP4, GIF, APNG, PNG or TXT |

Video import depends on the codecs in the file. For a single frame, pause
on the frame you want and choose PNG or TXT. GIF uses 10 ms timing steps
and binary transparency. MP4 fills transparent areas with black and pads
odd dimensions to even values.

### Rendering and encoding

For MP4, you can set **Renderer** and **Encoder** independently in **Output**.
Leave both on **Auto** to let Ashenmere choose for each job. The status bar
shows what ran. These choices last for the current session.

- **Renderer** — **CPU** works without a dedicated GPU. **GPU** uses
  Direct3D 11 and falls back to the CPU if rendering fails.
- **Encoder** — For MP4, **x264** encodes H.264 on the CPU. **NVENC** needs
  a compatible NVIDIA GPU. If hardware encoding fails, the export restarts
  with x264. Choose **GPU** and **x264** together to accelerate rendering
  while keeping software encoding.

Large animations may use `Ashenmere Data\Temp` next to the executable.
Leave room for temporary frames as well as the output. **Cancel** stops
the job and preserves any previous file at the destination.

## Clips and audio

Use **Play**, **Pause** and the timeline to review a clip. **Restart**
returns to the beginning of the selection.

- **Start (s)** and **Duration (s)** accept seconds or fractions. For example,
  enter `12.5` and `3` to export three seconds starting at 12.5 seconds.
  **Use full source** resets the selection, up to one hour. The forward
  sequence is limited to 432,000 frames.
- **FPS** — Enter `Source` to keep variable frame timing in MP4. For a fixed
  rate, enter a value from 1 to 120, including fractions such as `30000/1001`.
- **Loop** — **Repeat** plays forward. **Ping-pong** adds a reverse pass
  and exports without audio.
- **Unmute** affects playback only. To include audio in MP4, select
  **Keep source audio** when the video has an audio track and **Repeat**
  is selected. Ashenmere copies compatible AAC tracks or encodes the audio
  as AAC.

If an earlier MP4 came out too short after a precise trim, reopen the
original project and export it again with **FPS** set to `Source`.
Check the new clip before replacing the old file.

## Projects

**Save project** stores settings, timing and file paths in JSON. The media
stays in its original file. To move a project, save the JSON next to the
media first and move both files together. Choose **Open project** to resume.
Review the JSON for personal paths before sharing it.

## Keyboard shortcuts

| Action | Shortcut |
| --- | --- |
| Open media · Open project · Save project | **Ctrl+O** · **Ctrl+Shift+O** · **Ctrl+S** |
| Original · ASCII · Compare | **Ctrl+1** · **Ctrl+2** · **Ctrl+3** |
| Crop · Reset settings | **Ctrl+K** · **Ctrl+R** |
| Increase or decrease columns | **Ctrl+Up** · **Ctrl+Down** |
| Decrease or increase brightness | **Ctrl+Left** · **Ctrl+Right** |
| Play or pause · Restart | **Ctrl+Space** · **Ctrl+Home** |
| Choose PNG · Choose TXT | **Ctrl+P** · **Ctrl+T** |
| Copy ASCII · Export | **Ctrl+Shift+C** · **Ctrl+E** |
| Apply a field edit | **Enter** |
| Discard an edit, go back or cancel a running job | **Esc** |
| About / Licenses | **F1** |

## Command line

Run these examples from the extracted folder in PowerShell. Replace the
sample filenames with your own paths. Quote paths that contain spaces.

~~~powershell
$app = '.\Ashenmere ASCII.exe'
& $app --render photo.png poster.png | Out-Host
& $app --render photo.png poster.txt | Out-Host
& $app --export clip.mp4 preview.gif | Out-Host
& $app --export cut.json cut.apng | Out-Host
& $app --video clip.mp4 output.mp4 1280 720 | Out-Host
& $app --ffmpeg | Out-Host
~~~

- `--render` writes one frame as PNG or TXT. For a clip it uses the start
  of the selection.
- `--export` accepts media or a JSON project. The output extension selects
  the format. For an APNG input or a project set to APNG, `.png` also writes
  an animation. Use `--render` for a single PNG.
- `--video` writes MP4. The optional width and height go after the filename.
- `--ffmpeg` prints the bundled FFmpeg version and build configuration.

## Help

Press **F1** for **About / Licenses**. Choose **Read GPLv3**, **Notices** or
**Components**. Filter components by name and press **Enter** to move to
the list. Use the arrow keys to browse and **Esc** to go back. The viewer
reads **LICENSES.txt** next to the executable and works offline.

[Report a bug](https://github.com/apextalyn/ashenmere-ascii/issues) ·
[Report a security issue privately](https://github.com/apextalyn/ashenmere-ascii/blob/main/SECURITY.md)
