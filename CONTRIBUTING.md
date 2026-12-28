# Contributing

[Report a problem](#report-a-problem) · [Build and test](#build-and-test) ·
[Focused checks](#focused-checks) · [Code map](#code-map) ·
[Style](#editorial-style) · [Release](#prepare-a-release)

## Report a problem

[Open an issue](https://github.com/apextalyn/ashenmere-ascii/issues) for bugs and feature requests.
[Report a security issue privately](SECURITY.md).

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

The second command checks dependency origins and licenses, runs rustfmt,
Clippy and the tests, then builds one Windows ZIP in `dist/`. A successful
build replaces the ZIP for the same version. The build verifies
both files, their license index and image, text and video exports before
and after moving the extracted folder. The standard build needs no pip
install. It also checks both Git archive formats in a temporary Git index.
All source rehearsal files stay under `.runtime/`.

### Rebuild from a release

Starting with v0.1.3, use **Source code (zip)** or **Source code (tar.gz)**
on the [same release](https://github.com/apextalyn/ashenmere-ascii/releases/tag/v0.1.3)
as the executable. The release tag includes the dependencies. A download
of `main` is a developer checkout. For v0.1.1 and v0.1.2, use the separate
source ZIP on that release.

Extract the whole archive, including `.cargo`, to a fresh folder. Open a
shell inside the extracted project. Compare the following hash with the
one at the top of **LICENSES.txt** in the verified portable ZIP. GitHub
can [recompress source archives](https://docs.github.com/en/repositories/working-with-files/using-files/downloading-source-code-archives#stability-of-source-code-archives).
The manifest covers the individual files.

~~~powershell
Get-FileHash -Algorithm SHA256 .\SOURCE-SHA256SUMS.txt
~~~

Verify the extracted files against the manifest before running the build.
The first command below reads the files without executing project code.

~~~powershell
Get-Content .\SOURCE-SHA256SUMS.txt | ForEach-Object {
    $sha, $name = $_ -split '  ', 2
    if ((Get-FileHash -LiteralPath $name).Hash -ne $sha) { throw "Source mismatch in $name" }
}
pwsh -NoProfile -File packaging/windows/rebuild.ps1 -FetchTools
~~~

For an offline rebuild, replace `-FetchTools` with `-ToolArchives C:\tools\archives`.
Supply the tools listed in [toolchain.lock](packaging/windows/toolchain.lock).
Both modes read all [native sources](packaging/windows/native.lock) from
`vendor/native` and the [Rust library sources](packaging/windows/sources.lock)
from `vendor/sources`. Each archive must match its locked SHA-256.

The script verifies the inventory, rebuilds native libraries and shaders,
compares the new configurations and FFmpeg patch with `vendor/config`,
then tests and packages the editor. Cargo uses only `vendor/registry`.
The main build runs the live advisory check separately. See
`vendor/packages.json` for the release, test and resolver dependencies.
The original crates retain upstream fixtures, including two libloading
test DLLs. Neither DLL ships in the portable ZIP.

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

Pass `-Scale 1.5` for a high-DPI run or `-RequireNvenc` to require both
Direct3D 11 and NVIDIA encoding. The check keeps screenshots and results in
the evidence folder. It keeps the temporary profile only on failure.

Run [probe-ui.ps1](tools/probe-ui.ps1) the same way with `-Folder .runtime/editor`
and either `-Photo tests/fixtures/pattern.png` for latency or `-Smoke` for startup.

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

For [Ctrl+C cancellation](tools/check_cancel.py), set `$env:ASHEN_TEST_EXE = $exe`
and run `Invoke-AshenCheck 60 @('python','-B','tools/check_cancel.py')`.
On a system with Direct3D 11 and NVENC, use the same media environment for
[acceleration checks](tools/verify_acceleration.py) with `$exe` or
[pipeline measurements](tools/measure_pipeline.py) with the baseline and
candidate executables, in that order.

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
  in the [guide](docs/guide.md).
- Capture the actual editor. Leave out the desktop and personal paths.
  Keep the [screenshot](assets/screenshots/editor.png) at its original aspect
  ratio as a lossless PNG with 16 px transparent corners. Pair it with an
  actual ASCII export on the [cover](assets/cover.webp). Add descriptive
  alt text and a short caption. Credit source media.
- Use [the logo source](assets/logo.svg) for the README, the 256 px editor
  icon (`assets/ashenmere.png`) and all sizes in `assets/ashenmere.ico`.
  Keep the dark background and warm accent. For the [social preview](docs/social-preview.jpg),
  pair the name with a real ASCII export in a 1280 × 640 JPEG under 1 MB.
  Upload it in GitHub settings and check the public link preview.

## Prepare a release

1. Set the version in [Cargo.toml](Cargo.toml) and update Cargo.lock, the
   [badge](assets/release-badge.svg), README, guide, source links and notices.
   Use the version prefixed with `v` for both the tag and the GitHub title.
2. Record changes since the previous release once in [CHANGELOG.md](CHANGELOG.md)
   under a dated version heading linked to the release. Use the applicable
   sections in this order — `### Changes`, `### Bugfixes`, `### Compatibility`
   and `### Known limitations`. Omit empty sections. Put even a single
   improvement under `### Changes`. Include migration steps, test conditions
   and warnings. End with one line starting with `> **Source code** —`
   identifying the archives that include the matching sources and dependencies.
   Leave downloads in GitHub Assets and routine setup in the [guide](docs/guide.md#start).
3. Build from the reviewed, clean `main` commit. Review
   `.runtime/evidence/release-notes.md` and check links, badges and screenshots
   in both GitHub themes. Run the [editor checks](#editor-and-media) on the
   extracted ZIP. Rebuild the local Git export in a fresh directory on the
   same machine and compare the ZIPs before preparing the tag.

~~~powershell
$check = New-Item -ItemType Directory .runtime/rebuild -ErrorAction Stop
tar.exe -xf .runtime/evidence/tag.tar.gz --strip-components 1 -C $check.FullName
if ($LASTEXITCODE) { throw 'Extraction failed.' }
pwsh -NoProfile -File .runtime/rebuild/packaging/windows/rebuild.ps1 -ToolArchives .runtime/kit/downloads
if ($LASTEXITCODE) { throw 'Rebuild failed.' }
$zip = Get-Item dist/*_windows-x64.zip
if ((Get-FileHash $zip).Hash -ne (Get-FileHash ".runtime/rebuild/dist/$($zip.Name)").Hash) { throw 'Portable ZIPs differ.' }
~~~

### Tag the matching sources

After approval, use a detached worktree at the **same main commit**.
Only the local registry, source inputs, configuration and inventory are
added in its child commit. Check the tree ID against the rehearsal before
committing. Do not merge this child into `main`.

~~~powershell
$tag = python -B -c "import tomllib; print('v' + tomllib.load(open('Cargo.toml','rb'))['package']['version'])"
if ($LASTEXITCODE -or (git status --porcelain)) { throw 'Start with a clean checkout.' }
git worktree add --detach .runtime/release HEAD
if ($LASTEXITCODE) { throw 'Use a fresh release worktree.' }
tar.exe -xf .runtime/evidence/tag.tar.gz --strip-components 1 -C .runtime/release
if ($LASTEXITCODE) { throw 'Extraction failed.' }
git -C .runtime/release add -f -- vendor .cargo/config.toml SOURCE-SHA256SUMS.txt
if ($LASTEXITCODE) { throw 'Could not stage source inputs.' }
$tree = git -C .runtime/release write-tree
if ($LASTEXITCODE -or $tree -cne (Get-Content .runtime/evidence/release-tree.txt)) { throw 'Unexpected release tree.' }
git -C .runtime/release commit -m "build: include corresponding sources for $tag"
if ($LASTEXITCODE) { throw 'Source commit failed.' }
git -C .runtime/release tag -a $tag -m "Ashenmere ASCII $tag"
~~~

Verify the tag's commit, parent and tree before pushing that tag. Wait for
the Windows tag check. Download the two GitHub archives for the tag as
`.runtime/tag.zip` and `.runtime/tag.tar.gz`. From the original checkout,
compare both downloads with the exact source inventory used for the build.

~~~powershell
python -B -m tools.run_capped --gib 8 --seconds 180 -- python -B packaging/windows/source.py --check-archives .runtime/tag.zip .runtime/tag.tar.gz
~~~

Create a draft for the verified tag. Use the generated `release-notes.md`
as the body. The build puts requirements before the source note and ends
with links to the tagged guide, build instructions and credits.
Correct the inputs and rebuild if needed. Attach only the tested portable
ZIP and verify its SHA-256. Keep both automatic source links available for
the lifetime of the release. Publish only with maintainer approval.
Never replace or remove a published immutable release or its tag.
Codec patent clearance remains unresolved. See the [distribution notices](NOTICE.md#windows-distribution).
