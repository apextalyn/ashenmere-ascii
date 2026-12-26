# Contributing to Ashenmere ASCII

Use Windows x64, PowerShell 7, Git for Windows with Bash in its default
location and Python 3.15. Windows supplies curl, tar and the Direct3D shader
compiler. Use a short writable path such as `C:\work\ash` on a volume with
short names enabled. Run commands from the project root.

## Build from a checkout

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
licenses, runs rustfmt, Clippy and the tests, then verifies both archives.
The portable test unpacks the application, moves it and exercises image,
text and video exports. Cargo-deny can refresh its advisory database during
development. No Python packages are needed for the standard build.

## Rebuild from the matching source ZIP

Use `ashenmere-ascii_0.1.1_source.zip` beside the portable download.
Check the release asset digest before running its scripts. The automatic
GitHub source archives do not include the local registry or native sources.

Extract everything, including `.cargo`, to a fresh folder. To fetch the
developer tools, run the following command.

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

~~~powershell
. ./packaging/windows/environment.ps1
Invoke-AshenCheck 600 @('cargo','test','--release','--frozen','--','--nocapture')
~~~

See [the fixtures](tests/fixtures/README.md) for the font requirements.
For editor changes, extract the portable ZIP to a new `.runtime/editor`
folder. Run the following in the same shell on an interactive desktop.

~~~powershell
Invoke-AshenCheck 180 @('powershell.exe','-NoProfile','-File','tools/check_editor.ps1','-Folder','.runtime/editor','-Evidence','.runtime/evidence','-Movie','tests/fixtures/rotated-vfr.mp4')
~~~

Use `-Scale 1.5` for a high-DPI run or `-RequireNvenc` to require both
Direct3D 11 and NVIDIA encoding. The default Rust suite skips two benchmarks
and a physical GPU test. Run the latter with the `graphics_matrix` filter
and `-- --ignored` on suitable hardware.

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

## Changes and releases

Keep changes focused. In a pull request, describe the user-visible effect
and the checks you ran. List any untested hardware. Update [the changelog](CHANGELOG.md)
for changes that affect users.

Use the version in Cargo.toml for the tag and both ZIP names. Use the
changelog entry as the release notes. Keep the exact source ZIP beside the
portable ZIP. Check both asset digests. Publication requires separate
approval and resolution of the outstanding codec patent questions.
