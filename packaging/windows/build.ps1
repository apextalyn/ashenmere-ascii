# SPDX-License-Identifier: GPL-3.0-or-later
param([switch]$Reproduce)
. "$PSScriptRoot\environment.ps1"
Invoke-AshenCheck 180 @('python','-B','packaging/windows/verify.py')
if ($Reproduce) {
    if (!(Test-Path -LiteralPath 'vendor/registry/index') -or $env:CARGO_NET_OFFLINE -ne 'true') {
        throw 'Use rebuild.ps1 from an extracted source archive.'
    }
    # The local registry's directory name depends on its absolute path. Normalize rustc locations.
    $registry = @(Get-ChildItem -LiteralPath "$kit\cargo\registry\src" -Directory)
    if ($registry.Count -ne 1) {throw 'Expected one local source registry.'}
    $canonical = '.\.runtime\kit\cargo\registry\src\index.crates.io-1949cf8c6b5b557f'
    $env:CARGO_ENCODED_RUSTFLAGS += [char]31 + "--remap-path-prefix=$($registry[0].FullName)=$canonical"
    Write-Host 'Offline reproduction. The release gate checks RustSec separately.'
} else {
    Invoke-AshenCheck 450 @('cargo','deny','--locked','--all-features','check')
}
Invoke-AshenCheck 90 @('cargo','fmt','--all','--','--check')
Invoke-AshenCheck 1200 @('cargo','clippy','--all-targets','--release','--frozen','--','-D','warnings')
Invoke-AshenCheck 1500 @('cargo','test','--release','--frozen','--','--nocapture')
Invoke-AshenCheck 1500 @('cargo','build','--release','--frozen')
Invoke-AshenCheck 180 @('python','-B','packaging/windows/verify.py','--package')
Invoke-AshenCheck 180 @('python','-B','tools/check_portable.py')
if (!$Reproduce) {
    Invoke-AshenCheck 180 @('python','-B','packaging/windows/source.py')
}
