#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
cd "$(cygpath -u "$ASHEN_NATIVE")"
export SOURCE_DATE_EPOCH=1780000000
tools="$(cygpath -u "$ASHEN_TOOLS")"
export PATH="$tools/usr/bin:$tools/llvm-mingw-20261202-ucrt-x86_64/bin:/usr/bin:$(cygpath -u "$WINDIR")/System32"
export TMPDIR="$PWD/tmp"
mkdir -p tmp
export CC=clang CXX=clang++ AR=llvm-ar RANLIB=llvm-ranlib
export PKG_CONFIG_PATH="$PWD/sdk/lib/pkgconfig"
root="$PWD"
sdk="$PWD/sdk"
make -C nv-codec-headers-n13.0.19.0 PREFIX="$sdk" install
(
    cd x264-b35605ace3ddf7c1a5d67a2eb553f034aef41d55
    ./configure --host=x86_64-w64-mingw32 --prefix="$sdk" --enable-static --disable-cli --disable-opencl --bit-depth=8
    make -j8
    make install
)
cd ffmpeg-9.0.2
# Windows 10+ only. Restrict FFmpeg's runtime driver loads to System32.
grep -Fqx '#define LOAD_FLAGS (LOAD_LIBRARY_SEARCH_APPLICATION_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32)' compat/w32dlfcn.h
sed -i 's/^#define LOAD_FLAGS .*/#define LOAD_FLAGS LOAD_LIBRARY_SEARCH_SYSTEM32/' compat/w32dlfcn.h
./configure --prefix=/sdk --target-os=mingw32 --arch=x86_64 \
    --cc=clang --cxx=clang++ --host-cc=clang --ar=llvm-ar --ranlib=llvm-ranlib \
    --pkg-config=pkgconf --extra-cflags=-I../sdk/include --extra-ldflags=-L../sdk/lib \
    --disable-programs --disable-debug --disable-doc --disable-network --disable-autodetect \
    --disable-shared --enable-static --disable-avdevice --disable-avfilter --disable-everything \
    --enable-gpl --enable-version3 --enable-libx264 --enable-libdav1d --enable-ffnvcodec --enable-nvenc --enable-encoder=libx264,aac,h264_nvenc \
    --enable-decoder=h264,hevc,vp8,vp9,libdav1d,mpeg4,mjpeg,msmpeg4v2,msmpeg4v3,mpeg1video,mpeg2video,prores,rawvideo,ffv1,flv,aac,mp3,mp3float,opus,vorbis,flac,ac3,eac3,alac,pcm_s16le,pcm_s16be,pcm_s24le,pcm_s24be,pcm_s32le,pcm_f32le,pcm_u8 \
    --enable-parser=h264,hevc,vp8,vp9,av1,mpeg4video,mpegaudio,aac,opus,vorbis,flac,ac3,mjpeg \
    --enable-demuxer=mov,matroska,avi --enable-muxer=mp4 \
    --enable-protocol=file --enable-swscale --enable-swresample
make -j8
make DESTDIR="$root" install
