// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

use std::{env, path::PathBuf};
fn main() {
    println!("cargo:rerun-if-env-changed=ASHEN_SDK");
    println!("cargo:rerun-if-changed=native/media.c");
    let version = env!("CARGO_PKG_VERSION");
    if cfg!(windows) {
        for file in [
            "packaging/windows/app.rc",
            "packaging/windows/app.manifest",
            "assets/ashenmere.ico",
        ] {
            println!("cargo:rerun-if-changed={file}");
        }
        let out = PathBuf::from(env::var_os("OUT_DIR").unwrap()).join("ashenmere.o");
        let done = std::process::Command::new("llvm-windres")
            .args(["-i", "packaging/windows/app.rc", "-O", "coff", "-o"])
            .arg(&out)
            .arg(format!("-DAPP_VERSION={version}"))
            .arg(concat!("-DAPP_MAJOR=", env!("CARGO_PKG_VERSION_MAJOR")))
            .arg(concat!("-DAPP_MINOR=", env!("CARGO_PKG_VERSION_MINOR")))
            .arg(concat!("-DAPP_PATCH=", env!("CARGO_PKG_VERSION_PATCH")))
            .status()
            .expect("llvm-windres from the pinned LLVM-MinGW is required.");
        assert!(done.success(), "Could not embed Windows resources.");
        println!("cargo:rustc-link-arg-bin=ashenmere-ascii={}", out.display());
    }
    for file in ["native/gpu.hlsl", "native/gpu.c", "native/shader.c"] {
        println!("cargo:rerun-if-changed={file}");
    }
    // Compile the shaders on the build host. The portable app needs no shader compiler.
    let generated = PathBuf::from(env::var_os("OUT_DIR").unwrap());
    let tool = generated.join("shader.exe");
    assert!(
        std::process::Command::new("clang")
            .args(["-O2", "-municode", "native/shader.c", "-o"])
            .arg(&tool)
            .status()
            .expect("Build shader compiler")
            .success(),
        "Cannot build shader compiler."
    );
    assert!(
        std::process::Command::new(tool)
            .arg("native/gpu.hlsl")
            .arg(generated.join("shaders.h"))
            .status()
            .expect("Compile HLSL")
            .success(),
        "Cannot compile DirectCompute shaders."
    );
    cc::Build::new()
        .include(&generated)
        .file("native/gpu.c")
        .compile("ashen_gpu");

    let sdk = PathBuf::from(
        env::var_os("ASHEN_SDK")
            .expect("Set ASHEN_SDK to the verified FFmpeg SDK. See CONTRIBUTING.md."),
    );
    cc::Build::new()
        .include(sdk.join("include"))
        .file("native/media.c")
        .compile("ashen_media");
    let lib = sdk.join("lib");
    println!("cargo:rustc-link-search=native={}", lib.display());
    for name in [
        "avformat",
        "avcodec",
        "swscale",
        "swresample",
        "avutil",
        "x264",
        "dav1d",
    ] {
        let path = lib.join(format!("lib{name}.a"));
        assert!(path.is_file(), "Missing static library {}", path.display());
        println!("cargo:rerun-if-changed={}", path.display());
        println!("cargo:rustc-link-lib=static={name}");
    }
    for name in ["ole32", "user32", "bcrypt"] {
        println!("cargo:rustc-link-lib={name}");
    }
}
