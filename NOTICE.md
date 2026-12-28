# Ashenmere ASCII

Copyright © 2026 [apextalyn](https://github.com/apextalyn). The original Ashenmere code is free software under GNU GPL version 3 or any later version. The combined Windows executable is distributed under GPL version 3 because the Slint components use the GPL-3.0-only option. You may copy, modify and redistribute the work under the applicable license. There is no warranty, including for merchantability or fitness for a particular purpose. See LICENSE in the source tree or Read GPLv3 in the editor.

The Rust edition adapts the interface and documentation of [Ashenmere ASCII](https://github.com/apextalyn/ashenmere-ascii). The original artwork, screenshots and documentation by apextalyn retain [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The source archive includes the adapted documents and artwork. The README screenshot shows a cropped view of NASA's Apollo 8 photograph AS08-14-2383 alongside an ASCII rendering.

## Windows distribution

Keep the portable ZIP and its corresponding source available together. Starting with v0.1.3, both **Source code** downloads on the [matching GitHub release](https://github.com/apextalyn/ashenmere-ascii/releases/tag/v0.1.3) include the project, a local Cargo registry, native sources, the FFmpeg patch, Rust library sources and build instructions in CONTRIBUTING.md. Older releases have a separate source ZIP.

- Keep LICENSES.txt next to the executable. It contains the full license texts and notices, including the Windows dependency graph, build tools and macros, checksums and license choices. Press F1 and choose **Components** to read them offline. The Slint libraries and macros use GPLv3. No commercial or royalty-free Slint license is used.
- The IIR blur in resvg is based on Pascal Getreuer's gaussianiir2d.c (2011), used under the Simplified BSD License. See Getreuer-BSD.txt under resvg for the license and the header from the 2013 revision.
- Inter Variable 4.001 is embedded unchanged. The font metadata credits The Inter Project Authors, copyright 2016. The supplied Google Fonts notice credits The Inter Project Authors, copyright 2020. See Inter-OFL.txt and [Inter](https://rsms.me/inter/). Windows supplies Consolas Regular for local rendering. No Consolas font file is included.
- Portions of this software are copyright © 2026 The FreeType Project (www.freetype.org). All rights reserved. FreeType 2.14.3 uses the FreeType License. See FreeType-FTL.txt and FreeType-other.txt. The Rust libz-sys package includes zlib, which retains its own terms.
- FFmpeg 9.0.2 uses GPL version 3 or later with x264. On 26 December 2026 Ashenmere modified `compat/w32dlfcn.h` to restrict runtime driver loading to the Windows system directory. The exact edit and configuration are in `packaging/windows/media.sh`. The build reads local files and writes H.264 and AAC in MP4. See the FFmpeg and x264 entries in LICENSES.txt. The x264 sources permit GPL version 2 or later.
- CompuServe Incorporated owns the copyright in the Graphics Interchange Format and the GIF service mark. See [GIF89a, section 3](https://www.w3.org/Graphics/GIF/spec-gif89a.txt).
- This software is based in part on the work of the Independent JPEG Group. Ashenmere made no changes to FFmpeg's three IJG-derived files. The image crate includes a Rust translation of the IJG 9a JPEG transform for encoding. Ashenmere uses that encoder in tests. See the IJG README under the image crate notices.
- VideoLAN dav1d 1.5.4 uses BSD-2-Clause. See dav1d.txt, dav1d-authors.txt and x86inc.txt. The Alliance for Open Media Patent License 1.0 is reproduced in PATENTS for AV1. The patent terms are separate from the software licenses. This notice does not establish patent clearance.
- NVIDIA encoding uses the FFmpeg nv-codec-headers n13.0.19.0 interface. See NV Codec Headers in LICENSES.txt. The system supplies the graphics driver, NVENC and CUDA driver libraries. No driver, CUDA SDK or nonfree FFmpeg configuration is bundled.
- The build compiles Ashenmere HLSL using the Windows shader compiler. The application uses system DXGI, Direct3D 11, UCRT, WinMM, native dialogs, clipboard and accessibility services. See the Rust library, LLVM and MinGW runtime notices for toolchain components.

## Cascii

The Natural ramp preserves the order from [Cascii](https://github.com/cascii/cascii/tree/23fcf9d4c9cc5e345c512e858dc2bae36e487abc).

MIT License

Copyright (c) 2025 cascii contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
