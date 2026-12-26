# SPDX-License-Identifier: GPL-3.0-or-later
# Developer bootstrap only. Prepare in a new checkout from locked source archives.
param([switch]$Fetch)
. "$PSScriptRoot\environment.ps1"
$downloads = "$kit\downloads"
New-Item -ItemType Directory -Force -Path $downloads, $env:ASHEN_TOOLS, $env:ASHEN_NATIVE, "$kit\ftbuild", "$kit\llvmrust" | Out-Null
if (Test-Path "$kit\media\sdk") {throw 'An SDK already exists. Prepare a fresh workspace for a new build.'}
foreach ($line in Get-Content "$PSScriptRoot\toolchain.lock","$PSScriptRoot\native.lock","$PSScriptRoot\sources.lock") {
    $id,$digest,$url = $line.Split(' ')
    $leaf = $url.Split('/')[-1]
    $archive = Join-Path $downloads $leaf
    if ($id -eq 'rust-src' -and (Test-Path -LiteralPath "vendor\sources\$leaf")) {
        $archive = "vendor\sources\$leaf"
    }
    if (!(Test-Path -LiteralPath $archive) -and $Fetch) {
        curl.exe -q --proto '=https' --proto-redir '=https' -fsSL --retry 2 --max-time 480 -o $archive $url
        if ($LASTEXITCODE) {throw "Could not download $id"}
    }
    if ((Get-FileHash -LiteralPath $archive).Hash -ne $digest) {throw "SHA-256 mismatch for $id"}
    if ($id -eq 'rust-src') {continue}
    switch -Wildcard ($id) {
        'rust-*' {
            $component=$id.Substring(5)
            if ($component -eq 'rust-std') {$component+='-x86_64-pc-windows-gnullvm'}
            $dir=$leaf.Substring(0,$leaf.Length-7)
            tar.exe -xf $archive --strip-components 2 -C "$kit\llvmrust" "$dir/$component"
        }
        'cargo-deny' { tar.exe -xf $archive --strip-components 1 -C "$kit\llvmrust\bin" '*/cargo-deny.exe' }
        '*.whl' { tar.exe -xf $archive -C "$kit\ftbuild" }
        'freetype' { tar.exe -xf $archive -C "$kit\ftbuild" }
        '*.zst' { tar.exe -xf $archive -C $env:ASHEN_TOOLS usr/bin }
        'llvm.zip' { tar.exe -xf $archive -C $env:ASHEN_TOOLS }
        default { tar.exe -xf $archive -C $env:ASHEN_NATIVE }
    }
    if ($LASTEXITCODE) {throw "Could not extract $id"}
}
if ($Fetch) {Invoke-AshenCheck 900 @('cargo','fetch','--locked','--target','x86_64-pc-windows-gnullvm')}
Invoke-AshenCheck 180 @('cmake','-S',"$short\ftbuild\freetype-2.14.3",'-B',"$short\ftbuild\out",'-G','Ninja','-DCMAKE_BUILD_TYPE=Release',"-DCMAKE_INSTALL_PREFIX=$short\ft",'-DBUILD_SHARED_LIBS=OFF','-DFT_DISABLE_BZIP2=ON','-DFT_DISABLE_BROTLI=ON','-DFT_DISABLE_PNG=ON','-DFT_DISABLE_HARFBUZZ=ON','-DFT_DISABLE_ZLIB=ON')
Invoke-AshenCheck 240 @('cmake','--build',"$short\ftbuild\out",'--target','install','-j8')
# MSYS pkgconf must not reinterpret a Unicode Windows path.
$pc="$kit\ft\lib\pkgconfig\freetype2.pc"
(Get-Content $pc -Raw) -replace '(?m)^prefix=.*',("prefix="+$short.Replace('\','/')+'/ft') | Set-Content $pc
$originalPath=$env:PATH
$env:PATH="$env:ASHEN_TOOLS\usr\bin;$env:PATH"
$env:PYTHONPATH="$short\ftbuild"
$prefix=$env:ASHEN_NATIVE.Replace('\','/')+'/sdk'
Invoke-AshenCheck 240 @('python','-B','-m','mesonbuild.mesonmain','setup',"$short\media\dav-build","$short\media\dav1d-1.5.4","--prefix=$prefix",'--libdir=lib','--default-library=static','--buildtype=release','-Denable_tests=false','-Denable_tools=false')
Invoke-AshenCheck 300 @('ninja','-C',"$short\media\dav-build",'-j8','install')
$env:PATH=$originalPath
$env:PYTHONPATH=''
Invoke-AshenCheck 1800 @("$env:ProgramFiles\Git\usr\bin\bash.exe",'packaging/windows/media.sh')
Invoke-AshenCheck 180 @('python','-B','packaging/windows/verify.py','--record-native')
