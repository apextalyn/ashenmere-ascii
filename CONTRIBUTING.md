# Contributing

[Report a problem](#report-a-problem) · [Build and test](#build-and-test) ·
[Focused checks](#focused-checks) · [Code map](#code-map) ·
[Style](#editorial-style) · [Release](#prepare-a-release)

## Report a problem

[Open an issue](https://github.com/apextalyn/ashenmere-ascii/issues) for bugs and feature requests.
[Report a security issue privately](https://github.com/apextalyn/ashenmere-ascii/blob/main/SECURITY.md).

For a bug, include the Ashenmere ASCII version from **About / Licenses**
(**F1**), your Windows version, steps to reproduce it and the result you
expected. For media problems, include the input and output formats and the
renderer and encoder shown in the status bar. Review attachments before
sharing them. Project files can contain absolute paths.

## Build and test

Use Windows x64, PowerShell 7, Git for Windows with Bash in its default
location and Python 3.15. Windows supplies curl, tar and the Direct3D shader
compiler. Use a short, writable ASCII path without spaces, such as
`C:\work\ash`. Other locations need a usable Windows short path.
Run commands from the project root.

### Build from a checkout

~~~powershell
pwsh -NoProfile -File packaging/windows/prepare.ps1 -Fetch
pwsh -NoProfile -File packaging/windows/build.ps1
~~~

Run the first command once in a fresh checkout. It downloads the pinned
tools and sources, checks their hashes and builds FreeType, dav1d, x264 and
FFmpeg locally. The Rust host is `x86_64-pc-windows-gnullvm`. For offline
setup, prefill `.runtime/kit/downloads` and the local Cargo registry and omit
`-Fetch`. The build also needs a local RustSec database for offline checks.

Run the second command after changes. It checks dependency origins and
licenses, runs rustfmt, Clippy and the tests, then builds and verifies
both ZIPs in `dist/`. The portable test exercises image, text and video
exports before and after moving the extracted folder. The standard build
needs no separate pip install.

### Rebuild from the matching source ZIP

Download [`ashenmere-ascii_0.1.2_source.zip`](https://github.com/apextalyn/ashenmere-ascii/releases/download/v0.1.2/ashenmere-ascii_0.1.2_source.zip).
Check its SHA-256 against the [release](https://github.com/apextalyn/ashenmere-ascii/releases/tag/v0.1.2)
before running any scripts. GitHub's automatic source archives omit the
local Cargo registry and native sources.

Extract everything, including `.cargo`, to a fresh folder. From that folder,
run the following command to fetch the developer tools and rebuild the portable ZIP.

~~~powershell
pwsh -NoProfile -File packaging/windows/rebuild.ps1 -FetchTools
~~~

For an offline rebuild, replace `-FetchTools` with `-ToolArchives C:\tools\archives`.
Supply the 14 tool archives listed in [toolchain.lock](packaging/windows/toolchain.lock)
and [native.lock](packaging/windows/native.lock). The five archives already
in `vendor/native` are source inputs. The matching Rust library sources are
in `vendor/sources`.

The script checks the inventory and tool hashes, rebuilds native libraries
and shaders, runs the tests and verifies the portable ZIP. Cargo uses only
`vendor/registry`. Reproduction skips the live advisory check. The scripts
apply the FFmpeg edit recorded in `vendor/config/ffmpeg.patch` and regenerate
the configurations. See `vendor/packages.json` for the release, test and
resolver dependencies. Cargo archives retain upstream fixtures, including
two libloading test DLLs. Neither DLL ships in the portable ZIP.

## Focused checks

In a prepared checkout, open a fresh PowerShell 7 session. The first
command sets up the toolchain for that session only.

~~~powershell
. ./packaging/windows/environment.ps1
Invoke-AshenCheck 600 @('cargo','test','--release','--frozen','--','--nocapture')
~~~

See [the render fixtures](tests/fixtures/README.md) for the reference font.
Check the output for skipped comparisons. The default Rust suite also
skips two benchmarks and a physical GPU test. To run that test on a
Direct3D 11 adapter, use the same shell.

~~~powershell
Invoke-AshenCheck 600 @('cargo','test','--release','--frozen','graphics_matrix','--','--ignored')
~~~

### Editor and media

For the following checks, extract the portable ZIP into a fresh
`.runtime/editor` folder. Run the editor check on an interactive desktop.

~~~powershell
Invoke-AshenCheck 180 @('powershell.exe','-NoProfile','-File','tools/check_editor.ps1','-Folder','.runtime/editor','-Evidence','.runtime/evidence','-Movie','tests/fixtures/rotated-vfr.mp4')
~~~

Pass `-Scale 1.5` to the editor check for a high-DPI run or `-RequireNvenc`
to require both Direct3D 11 and NVIDIA encoding.

To check more media formats, prepare an isolated environment with the
[optional test packages](tools/requirements.txt). They provide independent
decoders and generate test inputs. They are never packaged with the app.

~~~powershell
python -m venv .runtime/media-tests
$py = '.runtime/media-tests/Scripts/python.exe'
& $py -m pip install --no-cache-dir -r tools/requirements.txt
$exe = '.runtime/editor/Ashenmere ASCII.exe'
foreach ($name in 'imports','video','animation') {
    Invoke-AshenCheck 240 @($py,'-B',"tools/verify_$name.py",$exe)
}
~~~

## Code map

- `src/main.rs` selects the CLI or Slint editor. `src/ui/` and `src/slint_ui.rs` connect the controls to `src/app.rs` and its worker.
- `src/source.rs` coordinates stills, animations, video and exports. `src/timing.rs` schedules frames. `src/project.rs` reads and writes JSON.
- `src/render.rs` and `src/render/` handle glyph calibration, sampling, CPU composition and the bridge to `native/gpu.c` and `native/gpu.hlsl`.
- `src/media.rs` wraps the FFmpeg adapter in `native/media.c`. `src/platform.rs` handles Windows integration and file replacement.
- `packaging/windows/` owns tool versions, native configuration, notices and packaging. `tools/` contains the resource guard and product checks.

## Editorial style

Keep pull requests focused. Describe the user-visible change and the checks
you ran. Distinguish tested Windows versions and hardware from unverified targets.

- Write in American English. Use one page title, sentence case for headings
  and **bold** for exact control names. Test examples in PowerShell.
- Keep the [README](README.md) short. Put settings, shortcuts and commands
  in the [guide](https://github.com/apextalyn/ashenmere-ascii/blob/main/docs/guide.md) and keep [the portable quick start](packaging/windows/quickstart.txt)
  usable offline.
- Capture the actual editor. Leave out the desktop and personal paths.
  Keep the [screenshot](assets/screenshots/editor.png) at its original aspect
  ratio as a lossless PNG with 16 px transparent corners. Pair it with an
  actual ASCII export on the [cover](assets/cover.webp). Add descriptive
  alt text and a short caption. Credit source media.
- Use [the logo source](assets/logo.svg) for the README, the 256 px editor
  icon (`assets/ashenmere.png`) and all sizes in `assets/ashenmere.ico`.
  Keep the dark background and warm accent. For the [social preview](https://github.com/apextalyn/ashenmere-ascii/blob/main/docs/social-preview.jpg),
  pair the name with a real ASCII export in a 1280 × 640 JPEG under 1 MB.
  Upload it in GitHub settings and check the public link preview.

## Prepare a release

1. Use [Cargo.toml](Cargo.toml) for the version, the `v`-prefixed tag and
   both ZIP names. Update the [release badge](assets/release-badge.svg),
   download links, guide and quick start together.
2. Record user-visible changes, known limitations and installation or upgrade steps in the [changelog](CHANGELOG.md), in that order. Omit empty sections. Keep each paragraph or list item on one line. For GitHub Releases, omit the version heading and promote H3 headings to H2. Keep the wording unchanged. Check links, badges and screenshots in GitHub's light and dark themes.
3. Attach the tested portable ZIP and matching source ZIP to the draft.
   Verify the target commit and both SHA-256 digests before publishing.
   GitHub locks the tag and assets on publication.

Publication requires the maintainer's approval. Codec patent clearance
remains unresolved. See the [distribution notices](NOTICE.md#windows-distribution).
