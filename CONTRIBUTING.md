# Contributing

Follow the [Windows setup](README.md#run-from-source-on-windows). Run the commands below from the repository root in PowerShell.

| Task | Command |
| --- | --- |
| Start the Qt Quick app | `.\START.bat` |
| Run the test suite | `.\tools\python.bat -m tools.run_capped --seconds 180 -- -m unittest discover -v` |
| Build a local Windows app | `.\BUILD-WINDOWS.bat --no-pause` |
| Check hardware encoders and run the WebGPU comparison | `.\tools\CHECK-GPU.bat` |
| Lint (optional) | `ruff check src tests tools` |

For focused tests, replace `discover -v` with `-v` and the module or test name. The Windows Job Object guard defaults to 2 GiB and reports peak commit and scratch-volume use. Use `--gpu` to sample VRAM on NVIDIA. The [project guidelines](AGENTS.md) give the limits for heavier tests.

Desktop tests need a display. NVENC checks require a working NVIDIA encoder. The [Sharp Default](baseline/sharp-default/README.md) and [Natural v2](baseline/natural-v2/README.md) tests report skips when historical fixtures or the recorded font and FreeType version are unavailable. Keep their fixtures and expected hashes fixed.

The [Windows workflow](https://github.com/apextalyn/ashenmere-ascii/actions/workflows/windows.yml) checks Python syntax and runs focused tests on pushes and pull requests to `main`.

## Local Windows builds

The build installs PyInstaller in `.runtime/build` and writes `dist/local/Ashenmere ASCII/Ashenmere ASCII.exe`. Keep the EXE beside its `_internal` folder. This task uses the native libraries in the Python wheels. A public package needs separate review of the exact bundled libraries, their notices and matching source, LGPL replacement instructions, and codec patents. Run tests separately before using a new build.

The GPU check writes `.runtime/logs/gpu-report.txt`. Answer `y` to run a pixel comparison in `.runtime/gpu`. If needed, place a compatible `ffmpeg.exe` beside `START.bat` or the packaged EXE to try it first for hardware encoding.

## Submit changes

Use [Issues](https://github.com/apextalyn/ashenmere-ascii/issues) for bugs and feature requests and the [private reporting form](SECURITY.md) for vulnerabilities. Keep pull requests focused and include your test results and relevant skips. Use concise Conventional Commits in English. Share media you have permission to publish and document the source and license of any new third-party material.
