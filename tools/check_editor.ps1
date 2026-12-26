# SPDX-FileCopyrightText: 2026 apextalyn
# SPDX-License-Identifier: GPL-3.0-or-later
# Run in Windows PowerShell, under tools.run_capped. Use only a disposable input fixture.
param(
    [Parameter(Mandatory)][string]$Folder,
    [Parameter(Mandatory)][string]$Evidence,
    [Parameter(Mandatory)][string]$Movie,
    [switch]$RequireNvenc,
    [ValidateSet("1","1.25","1.5","2")][string]$Scale="1"
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$runtime = (Resolve-Path -LiteralPath (Join-Path $root '.runtime')).Path
$dir = (Resolve-Path -LiteralPath $Folder).Path
$exe = (Resolve-Path -LiteralPath (Join-Path $dir 'Ashenmere ASCII.exe')).Path
$moviePath = (Resolve-Path -LiteralPath $Movie).Path
$proof = [IO.Path]::GetFullPath($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Evidence))
if (!$proof.StartsWith($runtime + '\',[StringComparison]::OrdinalIgnoreCase)) {throw 'Use an evidence folder under .runtime.'}
New-Item -ItemType Directory -Force -Path $proof | Out-Null
$work = (New-Item -ItemType Directory -Path (Join-Path $runtime ('editor-' + [Guid]::NewGuid().ToString('N')))).FullName
$env:TEMP = $env:TMP = $work
New-Item -ItemType Directory -Path "$work\Desktop","$work\Documents" | Out-Null
Add-Type -AssemblyName System.Drawing,UIAutomationClient,UIAutomationTypes
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
using System.Text;
using System.Drawing;
using System.Drawing.Imaging;
public static class EditorProbe {
    delegate bool Callback(IntPtr window,IntPtr data);
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] static extern bool EnumWindows(Callback callback,IntPtr data);
    [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr parent,Callback callback,IntPtr data);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] static extern int GetWindowThreadProcessId(IntPtr hwnd,out int pid);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr hwnd,StringBuilder s,int n);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr hwnd,int message,IntPtr wparam,IntPtr lparam);
    [DllImport("user32.dll")] static extern int GetDlgCtrlID(IntPtr hwnd);
    [DllImport("user32.dll")] static extern IntPtr GetDlgItem(IntPtr hwnd,int id);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern IntPtr SendMessageTimeout(IntPtr hwnd,int message,IntPtr wparam,string text,int flags,int ms,out IntPtr result);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hwnd,out Rectangle rect);
    [DllImport("user32.dll")] public static extern int GetSystemMetrics(int index);
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr hwnd,out Rectangle rect);
    [DllImport("user32.dll")] static extern bool ScreenToClient(IntPtr hwnd,ref Point point);
    [DllImport("user32.dll")] static extern bool PrintWindow(IntPtr hwnd,IntPtr hdc,int flags);
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr hwnd,IntPtr after,int x,int y,int width,int height,int flags);
    public static void Resize(int id,IntPtr hwnd,int width,int height) {
        if(!Owned(id,hwnd) || !SetWindowPos(hwnd,IntPtr.Zero,0,0,width,height,0x16))
            throw new InvalidOperationException("Could not resize the test window.");
    }
    public static bool Owned(int id,IntPtr hwnd) {
        int owner;
        return hwnd!=IntPtr.Zero && GetWindowThreadProcessId(hwnd,out owner)!=0 && owner==id;
    }
    static string Kind(IntPtr hwnd) {
        var name=new StringBuilder(160);
        GetClassName(hwnd,name,name.Capacity);
        return name.ToString();
    }
    public static IntPtr Dialog(int id) {
        var found=IntPtr.Zero;
        EnumWindows((hwnd,_)=>{
            if(Owned(id,hwnd) && IsWindowVisible(hwnd) && Kind(hwnd)=="#32770"){
                found=hwnd;
                return false;
            }
            return true;
        },IntPtr.Zero);
        return found;
    }
    static void Post(int id,IntPtr hwnd,int msg,int key,int code) {
        if(!Owned(id,hwnd) || !PostMessage(hwnd,msg,(IntPtr)key,(IntPtr)code))
            throw new InvalidOperationException("The target is not the test window.");
    }
    public static void Close(int id,IntPtr hwnd) { Post(id,hwnd,0x10,0,0); }
    // UI Automation Invoke skips pointer hit testing. Send one click to our own window.
    public static void Click(int id,IntPtr hwnd,int x,int y) {
        Point p=new Point(x,y);
        Rectangle bounds;
        if(!Owned(id,hwnd) || !ScreenToClient(hwnd,ref p) || !GetClientRect(hwnd,out bounds) || !bounds.Contains(p))
            throw new InvalidOperationException("Click target is outside the editor.");
        int xy=(p.Y<<16)|p.X;
        Post(id,hwnd,0x200,0,xy); // WM_MOUSEMOVE
        Post(id,hwnd,0x201,1,xy); // WM_LBUTTONDOWN
        Post(id,hwnd,0x202,0,xy); // WM_LBUTTONUP
    }
    public static void Key(int id,IntPtr hwnd,int vk,int scan,bool down) {
        Post(id,hwnd,down?256:257,vk,1+(scan<<16)+(down?0:unchecked((int)0xc0000000)));
    }
    public static void ExportKey(int id,IntPtr hwnd) {
        Key(id,hwnd,17,29,true);
        Key(id,hwnd,69,18,true);
        Post(id,hwnd,258,'e',1+(18<<16));
        Key(id,hwnd,69,18,false);
        Key(id,hwnd,17,29,false);
    }
    public static bool FileName(int id,IntPtr dialog,string path) {
        if(!Owned(id,dialog) || Kind(dialog)!="#32770") return false;
        IntPtr field=IntPtr.Zero;
        EnumChildWindows(dialog,(h,_)=>{
            int item=GetDlgCtrlID(h);
            if(Owned(id,h) && IsWindowVisible(h) && Kind(h)=="Edit" && (item==1001 || item==1148 || item==1152)){
                field=h;
                return false;
            }
            return true;
        },IntPtr.Zero);
        IntPtr ok=GetDlgItem(dialog,1),result;
        if(!Owned(id,field) || !Owned(id,ok)) return false;
        if(SendMessageTimeout(field,12,IntPtr.Zero,path,2,2000,out result)==IntPtr.Zero || result==IntPtr.Zero)
            throw new InvalidOperationException("Failed to fill the file name.");
        Post(id,ok,0xf5,0,0);
        return true;
    }
    public static void Capture(int id,IntPtr hwnd,string path) {
        Rectangle r;
        if(!Owned(id,hwnd) || !GetClientRect(hwnd,out r)) throw new InvalidOperationException("No client area.");
        using(var b=new Bitmap(r.Width,r.Height))
        using(var g=Graphics.FromImage(b)) {
            var hdc=g.GetHdc();
            try { if(!PrintWindow(hwnd,hdc,3)) throw new InvalidOperationException("PrintWindow failed."); }
            finally { g.ReleaseHdc(hdc); }
            b.Save(path,ImageFormat.Png);
        }
    }
}
"@ -ReferencedAssemblies System.Drawing
[void][EditorProbe]::SetProcessDPIAware()

function Get-EditorDigest([string]$path) {
    $hasher=[Security.Cryptography.SHA256]::Create()
    $file=[IO.File]::OpenRead($path)
    try { [BitConverter]::ToString($hasher.ComputeHash($file)).Replace('-','') }
    finally { $file.Dispose(); $hasher.Dispose() }
}
$events = New-Object Collections.Generic.List[string]
$report = [ordered]@{
    input=[IO.Path]::GetFileName($moviePath)
    exe_sha256=Get-EditorDigest $exe
    checks=$events
    scale=$Scale
    passed=$false
}
function Add-EditorCheck([string]$message) {
    $events.Add($message)
    Write-Host "PASS $message"
}
function Wait-EditorState([string]$expected,[scriptblock]$condition,[int]$seconds=8) {
    $clock=[Diagnostics.Stopwatch]::StartNew()
    do {
        if($proc.HasExited){throw "Editor closed while waiting for $expected"}
        $result=& $condition
        if($result){ return $result }
        Start-Sleep -Milliseconds 45
    } while($clock.Elapsed.TotalSeconds -lt $seconds)
    throw "Timeout waiting for $expected"
}
function Find-EditorControl([string]$name) {
    $filter=New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::NameProperty,$name)
    $node=$window.FindFirst([Windows.Automation.TreeScope]::Descendants,$filter)
    if($node -and $node.Current.ProcessId -ne $proc.Id){throw 'Unexpected element owner.'}
    return $node
}
function Get-EditorControl([string]$name) {
    Wait-EditorState $name { $node=Find-EditorControl $name; if($node -and $node.Current.IsEnabled){return $node} }
}
function Send-EditorClick([string]$name) {
    $rect=(Get-EditorControl $name).Current.BoundingRectangle
    [EditorProbe]::Click($proc.Id,$handle,[int]($rect.Left+$rect.Width/2),[int]($rect.Top+$rect.Height/2))
}
function Invoke-EditorButton([string]$name) {
    $element=Get-EditorControl $name
    foreach($kind in [Windows.Automation.InvokePattern]::Pattern,[Windows.Automation.TogglePattern]::Pattern) {
        $pattern=$null
        if($element.TryGetCurrentPattern($kind,[ref]$pattern)){
            if($kind -eq [Windows.Automation.InvokePattern]::Pattern){ $pattern.Invoke() } else { $pattern.Toggle() }
            Start-Sleep -Milliseconds 90
            return
        }
    }
    throw "No activation pattern on $name"
}
function Read-EditorSlider([string]$name) {
    $item=Get-EditorControl $name
    $item.GetCurrentPattern([Windows.Automation.RangeValuePattern]::Pattern).Current.Value
}
function Set-EditorSlider([string]$name,[double]$value) {
    $item=Get-EditorControl $name
    $item.GetCurrentPattern([Windows.Automation.RangeValuePattern]::Pattern).SetValue($value)
    Wait-EditorState "$name value" { [Math]::Abs((Read-EditorSlider $name)-$value) -lt .01 } | Out-Null
}
function Set-EditorText([string]$name,[string]$text) {
    $item=Get-EditorControl $name
    $item.SetFocus()
    Start-Sleep -Milliseconds 100
    $item.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern).SetValue($text)
    Start-Sleep -Milliseconds 100
    [EditorProbe]::Key($proc.Id,$handle,13,28,$true)
    [EditorProbe]::Key($proc.Id,$handle,13,28,$false)
    Start-Sleep -Milliseconds 120
}
function Complete-EditorDialog([string]$path) {
    if(!(Split-Path -Parent $path).Equals($work,[StringComparison]::OrdinalIgnoreCase)) {throw 'Use a private test path.'}
    Wait-EditorState 'file field' { [EditorProbe]::FileName($proc.Id,[EditorProbe]::Dialog($proc.Id),$path) } | Out-Null
    Wait-EditorState 'file dialog to close' { [EditorProbe]::Dialog($proc.Id) -eq [IntPtr]::Zero } | Out-Null
}
function Save-EditorCapture([string]$label) {
    Start-Sleep -Milliseconds 140
    [EditorProbe]::Capture($proc.Id,$handle,(Join-Path $proof "editor-$label.png"))
}

$psi=New-Object Diagnostics.ProcessStartInfo
$psi.UseShellExecute=$false
$psi.FileName=$exe
$psi.WorkingDirectory=$dir
$psi.Arguments='"'+$moviePath+'"'
$psi.CreateNoWindow=$true
$psi.EnvironmentVariables.Clear()
foreach($key in 'SYSTEMROOT','WINDIR','SystemDrive','NUMBER_OF_PROCESSORS','PROCESSOR_ARCHITECTURE') {
    $psi.EnvironmentVariables[$key]=[Environment]::GetEnvironmentVariable($key)
}
$psi.EnvironmentVariables['SLINT_SCALE_FACTOR']=$Scale
$psi.EnvironmentVariables['PATH']="$env:WINDIR\System32;$env:WINDIR"
foreach($key in 'USERPROFILE','LOCALAPPDATA','APPDATA','TEMP','TMP') { $psi.EnvironmentVariables[$key]=$work }

$proc=[Diagnostics.Process]::Start($psi)
try {
    $handle=Wait-EditorState 'editor window' {
        $proc.Refresh()
        if($proc.MainWindowTitle -eq 'Ashenmere ASCII' -and [EditorProbe]::Owned($proc.Id,$proc.MainWindowHandle)){return $proc.MainWindowHandle}
    } 18
    $window=[Windows.Automation.AutomationElement]::FromHandle($handle)
    Get-EditorControl 'Play' | Out-Null
    Add-EditorCheck 'Movie opened'
    $nodes=$window.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.Condition]::TrueCondition)
    $snapshot=foreach($node in $nodes){
        [pscustomobject]@{name=$node.Current.Name;role=$node.Current.ControlType.ProgrammaticName;focus=$node.Current.IsKeyboardFocusable;enabled=$node.Current.IsEnabled;patterns=@($node.GetSupportedPatterns() | ForEach-Object {$_.ProgrammaticName})}
    }
    ConvertTo-Json -InputObject @($snapshot) -Depth 4 | Set-Content -LiteralPath (Join-Path $proof 'editor-controls.json') -Encoding utf8
    Get-EditorControl 'Export' | Out-Null
    $draft=Get-EditorControl 'Columns value'
    $draft.SetFocus()
    Start-Sleep -Milliseconds 100
    $draft.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern).SetValue('46')
    Wait-EditorState 'draft blocks outdated export' {!(Find-EditorControl 'Export').Current.IsEnabled} | Out-Null
    [EditorProbe]::ExportKey($proc.Id,$handle)
    Start-Sleep -Milliseconds 250
    if([EditorProbe]::Dialog($proc.Id) -ne [IntPtr]::Zero){throw 'Shortcut opened export with an uncommitted value.'}
    Wait-EditorState 'shortcut commits field first' {(Read-EditorSlider 'Columns') -eq 46} | Out-Null
    Add-EditorCheck 'Uncommitted field cannot export a stale preview'
    Set-EditorSlider 'Columns' 40
    Set-EditorSlider 'Brightness' .1
    Add-EditorCheck 'Columns 40, brightness 0.1'
    Get-EditorControl 'Export' | Out-Null
    Send-EditorClick 'About / Licenses'
    Get-EditorControl 'Licenses folder' | Out-Null
    Add-EditorCheck 'About / Licenses responds to one click'
    Save-EditorCapture 'about'
    foreach($page in @(
        @{button='Read GPLv3'; name='GPLv3 text'; file='LICENSE'},
        @{button='Notices'; name='Notice text'; file='NOTICE.md'}
    )) {
        Send-EditorClick $page.button
        $reader=Get-EditorControl $page.name
        $value=$reader.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern).Current
        $expected=[IO.File]::ReadAllText((Join-Path $dir $page.file))
        if(!$value.IsReadOnly -or $value.Value -cne $expected){throw "Incorrect or editable $($page.file)"}
        [EditorProbe]::Key($proc.Id,$handle,27,1,$true)
        [EditorProbe]::Key($proc.Id,$handle,27,1,$false)
        Get-EditorControl $page.button | Out-Null
    }
    Send-EditorClick 'Close'
    Wait-EditorState 'return to About / Licenses' { (Get-EditorControl 'About / Licenses').Current.HasKeyboardFocus } | Out-Null
    if((Read-EditorSlider 'Columns') -ne 40){throw 'About changed the project.'}
    Add-EditorCheck 'Offline GPL and notices match the portable files, Esc and focus return'
    Save-EditorCapture 'movie'
    $initial=New-Object Drawing.Rectangle
    if(![EditorProbe]::GetWindowRect($handle,[ref]$initial)){throw 'Missing editor bounds'}
    $outerWidth=$initial.Width-$initial.X
    $outerHeight=$initial.Height-$initial.Y
    $report.initial_outer_px=@($outerWidth,$outerHeight)
    $report.screen_px=@([EditorProbe]::GetSystemMetrics(0),[EditorProbe]::GetSystemMetrics(1))
    if($outerHeight -gt $report.screen_px[1] -or $outerWidth -gt $report.screen_px[0]){throw 'The starting window exceeds the screen'}
    $factor=[double]$Scale
    [EditorProbe]::Resize($proc.Id,$handle,[int](700*$factor+16),[int](540*$factor+40))
    Invoke-EditorButton 'Output'
    Wait-EditorState 'focus on Canvas' {(Get-EditorControl 'Canvas').Current.HasKeyboardFocus} | Out-Null
    $shownFormat=(Get-EditorControl 'Format').GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern).Current.Value
    if($shownFormat -ne 'MP4'){throw "Expected visible MP4 selection, found $shownFormat"}
    Add-EditorCheck 'Visible format matches the MP4 export'
    Save-EditorCapture 'compact'
    [EditorProbe]::Key($proc.Id,$handle,9,15,$true)
    [EditorProbe]::Key($proc.Id,$handle,9,15,$false)
    Wait-EditorState 'focus on Format' {(Get-EditorControl 'Format').Current.HasKeyboardFocus} | Out-Null
    [EditorProbe]::Resize($proc.Id,$handle,[int](620*$factor+16),[int](350*$factor+40))
    Start-Sleep -Milliseconds 220
    $combo=(Get-EditorControl 'Format').Current
    $outer=$window.Current.BoundingRectangle
    if(!$combo.HasKeyboardFocus -or $combo.BoundingRectangle.Top -lt $outer.Top -or $combo.BoundingRectangle.Bottom -gt $outer.Bottom){throw 'Focused setting scrolled out of view'}
    Save-EditorCapture 'minimum'
    foreach($next in 'Renderer Auto','Renderer CPU','Renderer GPU','Encoder Auto','Encoder x264','Encoder NVENC','Start (s)','Duration (s)','FPS','Loop','Keep source audio','Use full source') {
        [EditorProbe]::Key($proc.Id,$handle,9,15,$true)
        [EditorProbe]::Key($proc.Id,$handle,9,15,$false)
        # UI Automation can report focus before the scroll position catches up.
        Wait-EditorState "visible focus on $next" {
            $node=(Get-EditorControl $next).Current
            $top=(Get-EditorControl 'Output').Current.BoundingRectangle.Bottom
            $bottom=(Get-EditorControl 'Reset settings').Current.BoundingRectangle.Top
            $node.HasKeyboardFocus -and $node.BoundingRectangle.Top -ge $top -and $node.BoundingRectangle.Bottom -le $bottom
        } | Out-Null
    }
    Add-EditorCheck 'Twelve output controls stay visible while tabbing at minimum size'
    Invoke-EditorButton 'Appearance'
    Wait-EditorState 'focus on Characters' {(Get-EditorControl 'Characters').Current.HasKeyboardFocus} | Out-Null
    [EditorProbe]::Resize($proc.Id,$handle,$outerWidth,$outerHeight)
    Start-Sleep -Milliseconds 300
    Add-EditorCheck 'Compact window, section focus, Tab and resize'
    $timeline='Playback position in seconds'
    Invoke-EditorButton 'Play'
    Wait-EditorState 'position advance' { (Read-EditorSlider $timeline) -gt .02 } | Out-Null
    Invoke-EditorButton 'Pause'
    Set-EditorSlider $timeline .7
    Invoke-EditorButton 'Restart'
    Wait-EditorState 'restart near zero' { (Read-EditorSlider $timeline) -lt .25 } | Out-Null
    if(Find-EditorControl 'Pause'){Invoke-EditorButton 'Pause'}
    Add-EditorCheck 'Play, pause, seek to 0.7 seconds, restart'
    Invoke-EditorButton 'Crop'
    Set-EditorText 'Left percent' '200'
    Wait-EditorState 'invalid crop blocked' {!(Find-EditorControl 'Apply crop').Current.IsEnabled} | Out-Null
    Set-EditorText 'Left percent' '10'
    Save-EditorCapture 'crop'
    Invoke-EditorButton 'Apply crop'
    Invoke-EditorButton 'Clear crop'
    Wait-EditorState 'crop cleared' { !(Find-EditorControl 'Clear crop') } | Out-Null
    Add-EditorCheck 'Numeric crop and clear'
    Send-EditorClick 'Open media'
    $dialog=Wait-EditorState 'Open media on first click' {
        $d=[EditorProbe]::Dialog($proc.Id)
        if($d -ne [IntPtr]::Zero){return $d}
    }
    [EditorProbe]::Close($proc.Id,$dialog)
    Wait-EditorState 'open dialog to close' { [EditorProbe]::Dialog($proc.Id) -eq [IntPtr]::Zero } | Out-Null
    Add-EditorCheck 'Open media responds to one click'
    $project=Join-Path $work 'sample.json'
    Get-EditorControl 'Export' | Out-Null
    Invoke-EditorButton 'Save project'
    Complete-EditorDialog $project
    Wait-EditorState 'project commit' {Test-Path -LiteralPath $project} | Out-Null
    $saved=Get-Content $project -Raw -Encoding utf8 | ConvertFrom-Json
    if($saved.settings.columns -ne 40 -or [Math]::Abs($saved.settings.brightness-.1) -gt .001){throw 'Unexpected saved settings.'}
    Set-EditorSlider 'Columns' 65
    Invoke-EditorButton 'Open project'
    Complete-EditorDialog $project
    Wait-EditorState 'restored columns' { (Read-EditorSlider 'Columns') -eq 40 } | Out-Null
    Add-EditorCheck 'Native save/open project restored settings'
    $mp4=Join-Path $work 'sample.mp4'
    Get-EditorControl 'Export' | Out-Null
    [EditorProbe]::ExportKey($proc.Id,$handle)
    Start-Sleep -Milliseconds 650
    $report.ctrl_e=[EditorProbe]::Dialog($proc.Id) -ne [IntPtr]::Zero
    if($report.ctrl_e){ Add-EditorCheck 'Ctrl+E opened the native export dialog' }
    else {
        Write-Warning 'Ctrl+E unavailable. Testing export through the application button.'
        Invoke-EditorButton 'Export'
    }
    Complete-EditorDialog $mp4
    Wait-EditorState 'MP4 export' { Test-Path -LiteralPath $mp4 } 45 | Out-Null
    $bytes=[IO.File]::ReadAllBytes($mp4)
    if ($bytes.Length -lt 200 -or [Text.Encoding]::ASCII.GetString($bytes,4,4) -ne 'ftyp') {throw 'Invalid MP4 output.'}
    $report.mp4_bytes=$bytes.Length
    Add-EditorCheck 'MP4 output via native save dialog'
    if($RequireNvenc) {
        Set-EditorSlider 'Columns' 80
        Get-EditorControl 'Export' | Out-Null
        $accelerated=Join-Path $work 'accelerated.mp4'
        Invoke-EditorButton 'Export'
        Complete-EditorDialog $accelerated
        Wait-EditorState 'accelerated MP4' {Test-Path -LiteralPath $accelerated} 50 | Out-Null
        Wait-EditorState 'actual D3D11 and NVENC status' {Find-EditorControl "Export complete $([char]183) Direct3D 11 $([char]183) NVENC"} | Out-Null
        Save-EditorCapture 'accelerated'
        $report.hardware_bytes=(Get-Item -LiteralPath $accelerated).Length
        Add-EditorCheck 'Real Direct3D 11 and NVENC export'
        Invoke-EditorButton 'Output'
        Invoke-EditorButton 'Renderer GPU'
        Invoke-EditorButton 'Encoder x264'
        $mixed=Join-Path $work 'mixed.mp4'
        Invoke-EditorButton 'Export'
        Complete-EditorDialog $mixed
        Wait-EditorState 'GPU and x264' {Find-EditorControl "Export complete $([char]183) Direct3D 11 $([char]183) x264"} 50 | Out-Null
        $report.mixed_bytes=(Get-Item -LiteralPath $mixed).Length
        Save-EditorCapture 'mixed'
        Add-EditorCheck 'Independent GPU rendering and x264 encoding'
        Invoke-EditorButton 'Renderer CPU'
        Wait-EditorState 'software renderer' {Find-EditorControl "Ready $([char]183) CPU"} | Out-Null
        $software=Join-Path $work 'software.mp4'
        Invoke-EditorButton 'Export'
        Complete-EditorDialog $software
        Wait-EditorState 'software MP4' {Test-Path -LiteralPath $software} 50 | Out-Null
        Wait-EditorState 'actual x264 status' {Find-EditorControl "Export complete $([char]183) CPU $([char]183) x264"} | Out-Null
        $report.software_bytes=(Get-Item -LiteralPath $software).Length
        $report.x264_sha256=Get-EditorDigest $mixed
        if((Get-EditorDigest $software) -ne $report.x264_sha256){throw 'GPU and CPU x264 files differ'}
        Add-EditorCheck 'CPU and GPU produced identical x264 files'
        Invoke-EditorButton 'Renderer Auto'
        Invoke-EditorButton 'Encoder NVENC'
        Invoke-EditorButton 'Appearance'
    }
    Set-EditorSlider 'Columns' 175
    $cancelled=Join-Path $work 'cancelled.mp4'
    Send-EditorClick 'Export'
    Complete-EditorDialog $cancelled
    Get-EditorControl 'Cancel' | Out-Null
    Add-EditorCheck 'Export responds to one click'
    Save-EditorCapture 'progress'
    Invoke-EditorButton 'Cancel'
    Get-EditorControl 'Export' | Out-Null
    if(Test-Path -LiteralPath $cancelled){throw 'Cancelled job published output.'}
    Add-EditorCheck 'Cancel preserved an absent target'
    $abandoned=Join-Path $work 'closed.mp4'
    Invoke-EditorButton 'Export'
    Complete-EditorDialog $abandoned
    Get-EditorControl 'Cancel' | Out-Null
    [EditorProbe]::Close($proc.Id,$handle)
    Get-EditorControl 'Keep working' | Out-Null
    Save-EditorCapture 'close'
    Invoke-EditorButton 'Cancel job and exit'
    if(!$proc.WaitForExit(9000) -or $proc.ExitCode -ne 0){throw 'Unclean shutdown.'}
    if((Test-Path -LiteralPath $abandoned) -or (Get-ChildItem -LiteralPath $work -Force -Filter '.ashenmere-*')){throw 'Shutdown left an output or draft.'}
    Add-EditorCheck 'Close confirmation, cancellation and clean shutdown'
    $report.passed=$true
} catch {
    $report.error=$_.Exception.Message.Replace($root,'<ROOT>')
    $report.line=$_.InvocationInfo.ScriptLineNumber
    if($handle -and !$proc.HasExited -and [EditorProbe]::Dialog($proc.Id) -eq [IntPtr]::Zero) {
        Save-EditorCapture 'failure'
    }
    throw
} finally {
    if(!$proc.HasExited){
        $dialog=[EditorProbe]::Dialog($proc.Id)
        if($dialog -ne [IntPtr]::Zero){[EditorProbe]::Close($proc.Id,$dialog)}
        if([EditorProbe]::Owned($proc.Id,$handle)){[EditorProbe]::Close($proc.Id,$handle)}
        if(!$proc.WaitForExit(2500)){$proc.Kill(); $proc.WaitForExit(3000) | Out-Null}
    }
    $report | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $proof 'editor-check.json') -Encoding utf8
    $proc.Dispose()
}
