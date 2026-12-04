# Releasing a Windows build

End users of a release package do **not** need Python. The package is a
PyInstaller `--onedir` build of the same code that `START.bat` runs; Python 3.15
is only needed to run from source or to build.

## Automated build (GitHub Actions)

The [release workflow](../.github/workflows/release.yml) runs `BUILD-WINDOWS.bat`
on `windows-2025` with Python 3.15 and produces:

- `Ashenmere-ASCII-<tag>-windows-x64.zip` — the app folder (`Ashenmere ASCII.exe`
  plus `_internal`), with `LICENSE`, `NOTICE.md`, `THIRD-PARTY-NOTICES.md` and
  `LICENSES/` copied next to the EXE;
- `…zip.sha256` — the checksum.

Triggers:

| Trigger | Result |
| --- | --- |
| Push a tag `vX.Y.Z` | Build + **draft** release for that tag |
| *Run workflow* with a `tag` | Build + draft release (tag created on publish) |
| *Run workflow* without a tag | Build only, downloadable workflow artifact |

```powershell
git tag v0.1.0
git push origin v0.1.0
```

The release is always created as a **draft**. Nothing becomes public until a
maintainer presses *Publish* on GitHub.

## Checklist before publishing a draft

The README states that a public package is pending review of third-party
distribution terms. Before publishing, confirm:

1. **Bundled native libraries.** List `_internal` and match each DLL (Qt/PySide6,
   OpenCV, FFmpeg from `av` and `imageio-ffmpeg`, wgpu-native, NumPy BLAS) against
   [THIRD-PARTY-NOTICES.md](../THIRD-PARTY-NOTICES.md).
2. **LGPL/GPL obligations.** Qt and FFmpeg builds require the corresponding
   source offer and replacement instructions; the `--onedir` layout keeps the
   DLLs replaceable. Link the exact upstream source versions in the release notes.
3. **Codec patents.** Decide whether H.264/AAC encoders may ship in the target
   regions, or exclude them.
4. **Smoke test** on a clean Windows 10/11 x64 machine without Python: unpack,
   start, open an image and a video, export PNG and MP4.
5. **SmartScreen.** The EXE is unsigned; Windows will warn on first launch.
   Mention this in the release notes or add code signing.

## Local build

```powershell
.\BUILD-WINDOWS.bat --no-pause
```

Output: `dist\local\Ashenmere ASCII\Ashenmere ASCII.exe`.
