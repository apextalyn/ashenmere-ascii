# SPDX-License-Identifier: GPL-3.0-or-later
# Rebuild an extracted source archive in a fresh directory.
param([string]$ToolArchives, [switch]$FetchTools)
$ErrorActionPreference = 'Stop'
if ([bool]$ToolArchives -eq [bool]$FetchTools) {throw 'Use either -ToolArchives PATH or -FetchTools.'}
if ($ToolArchives) { $tools = (Resolve-Path -LiteralPath $ToolArchives).Path }
$root = (Resolve-Path -LiteralPath "$PSScriptRoot\..\..").Path
Set-Location -LiteralPath $root
if (Test-Path -LiteralPath '.runtime\kit') {throw 'Extract the source archive into a fresh folder.'}
if (!(Test-Path -LiteralPath 'vendor\registry\index')) {throw 'Missing the local Cargo registry.'}
python -B -m tools.run_capped --gib 8 --seconds 180 -- python -B packaging/windows/source.py --verify
if ($LASTEXITCODE) {throw 'Source verification failed.'}
$downloads = New-Item -ItemType Directory -Path '.runtime\kit\downloads'
$env:CARGO_NET_OFFLINE='true'
$env:PYTHONDONTWRITEBYTECODE='1'
foreach ($lock in 'native.lock','toolchain.lock') {
    foreach ($line in Get-Content -LiteralPath (Join-Path $PSScriptRoot $lock)) {
        $id,$digest,$url = $line.Split(' ')
        $leaf = $url.Split('/')[-1]
        $archive = Join-Path $downloads.FullName $leaf
        if ($lock -eq 'native.lock') {
            Copy-Item -LiteralPath "vendor\native\$leaf" -Destination $archive
        } elseif ($FetchTools) {
            curl.exe -q --proto '=https' --proto-redir '=https' -fsSL --retry 2 --max-time 480 -o $archive $url
            if ($LASTEXITCODE) {throw "Could not download $id"}
        } else {
            Copy-Item -LiteralPath (Join-Path $tools $leaf) -Destination $archive
        }
        if ((Get-FileHash -LiteralPath $archive).Hash -ne $digest) {throw "Bad input for $id"}
    }
}
# Keep the bootstrap and build environments independent, just as on a developer machine.
foreach ($step in 'prepare','build') {
    $options = @()
    if ($step -eq 'build') {
        python -B -m tools.run_capped --gib 8 --seconds 180 -- python -B packaging/windows/source.py --check-config
        if ($LASTEXITCODE) {throw 'Native configuration verification failed.'}
        $options += '-Reproduce'
    }
    pwsh -NoLogo -NoProfile -File "$PSScriptRoot\$step.ps1" @options
    if ($LASTEXITCODE) {throw "Failed to $step the Windows build"}
}
