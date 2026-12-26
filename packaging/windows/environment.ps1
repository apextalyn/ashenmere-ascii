# SPDX-License-Identifier: GPL-3.0-or-later
# Dot-source only in a dedicated developer PowerShell process. No machine settings.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
Set-Location -LiteralPath $root
$kit = Join-Path $root '.runtime\kit'
New-Item -ItemType Directory -Force -Path $kit, "$root\.runtime\tmp" | Out-Null
$short = (New-Object -ComObject Scripting.FileSystemObject).GetFolder($kit).ShortPath
if ($short -match '[^\x21-\x7e]') {throw 'For the native build use a short ASCII checkout path or a volume with short names.'}
$env:CARGO_HOME = "$kit\cargo"
$env:CARGO_TARGET_DIR = "$kit\target"
$env:ASHEN_SDK = "$kit\media\sdk"
$env:ASHEN_NATIVE = "$short\media"
$env:ASHEN_TOOLS = "$short\tool\native"
$env:PKG_CONFIG = "$env:ASHEN_TOOLS\usr\bin\pkgconf.exe"
$env:PKG_CONFIG_PATH = "$short\ft\lib\pkgconfig"
$env:PKG_CONFIG_ALL_STATIC = '1'
$env:CC = 'clang'
$env:CXX = 'clang++'
$env:AR = 'llvm-ar'
$env:CARGO_BUILD_JOBS = '8'
$env:TEMP = $env:TMP = "$root\.runtime\tmp"
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONUTF8 = '1'
$env:PATH = "$short\ftbuild\cmake\data\bin;$short\ftbuild\ninja-1.13.0.data\scripts;$kit\llvmrust\bin;$env:ASHEN_TOOLS\llvm-mingw-20261202-ucrt-x86_64\bin;$env:PATH;$env:ProgramFiles\Git\usr\bin"
$env:CARGO_ENCODED_RUSTFLAGS = @("--remap-path-prefix=$root=.","--remap-path-prefix=$short=.kit","--remap-path-prefix=$($root.Replace('\','/'))=.",'-Clink-arg=-Wl,--no-insert-timestamp') -join [char]31

function Invoke-AshenCheck([int]$Seconds, [string[]]$Command) {
    python -B -m tools.run_capped --gib 8 --seconds $Seconds -- @Command
    if ($LASTEXITCODE) {throw "Check failed ($LASTEXITCODE) $Command"}
}
