# SPDX-License-Identifier: GPL-3.0-or-later
# Run with Windows PowerShell under tools.run_capped. Test only application-owned windows.
param([Parameter(Mandatory)][string]$Folder,[string]$Photo,[switch]$Smoke,[int]$Runs=1,[int]$Steps=8,[string]$Tag='ui',[string]$Scale,[ValidateSet("auto","cpu","d3d11")][string]$Renderer="auto")
$ErrorActionPreference='Stop'
if ($Runs -lt 1 -or (!$Smoke -and $Steps -lt 1)) {
    throw 'Use at least one run and at least one step per latency measurement.'
}
if (!$Smoke -and [string]::IsNullOrWhiteSpace($Photo)) {
    throw 'Pass -Photo with an input image to measure latency, or use -Smoke.'
}
if ($Photo) {
    if (!(Test-Path -LiteralPath $Photo -PathType Leaf)) {throw "Input image not found: $Photo"}
    $photoPath=(Resolve-Path -LiteralPath $Photo).Path
}
Add-Type -AssemblyName System.Drawing,UIAutomationClient,UIAutomationTypes
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class WindowProbe {
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr w,IntPtr hdc,int flags);
    [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr w, out System.Drawing.Rectangle r);
    [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr w,int msg,int key,int code);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr w,StringBuilder text,int n);
    public static string Caption(IntPtr w) {var s=new StringBuilder(160);GetWindowText(w,s,160);return s.ToString();}
}
"@ -ReferencedAssemblies System.Drawing
[void][WindowProbe]::SetProcessDPIAware()
$proof=Join-Path $PWD '.runtime\evidence'
$dir=(Resolve-Path -LiteralPath $Folder).Path
$exe=Join-Path $dir 'Ashenmere ASCII.exe'
$records=@()
foreach($trial in 1..$Runs) {
    $psi=New-Object Diagnostics.ProcessStartInfo
    $psi.UseShellExecute=$false
    $psi.FileName=$exe
    $psi.WorkingDirectory=$dir
    if($Photo){$psi.Arguments='"'+$photoPath+'"'}
    $psi.CreateNoWindow=$true
    $psi.EnvironmentVariables.Clear()
    foreach($key in 'SYSTEMROOT','WINDIR','TEMP','TMP','SystemDrive','NUMBER_OF_PROCESSORS','PROCESSOR_ARCHITECTURE') {
        $psi.EnvironmentVariables[$key]=[Environment]::GetEnvironmentVariable($key)
    }
    $psi.EnvironmentVariables['PATH']="$env:WINDIR\System32;$env:WINDIR"
    if($Scale){$psi.EnvironmentVariables['SLINT_SCALE_FACTOR']=$Scale}
    $psi.EnvironmentVariables['ASHEN_RENDERER']=$Renderer
    if(!$Smoke){$psi.EnvironmentVariables['ASHEN_BENCH']='1'}
    $psi.EnvironmentVariables['USERPROFILE']=$env:TEMP
    $psi.EnvironmentVariables['LOCALAPPDATA']=$env:TEMP
    $psi.EnvironmentVariables['APPDATA']=$env:TEMP
    $clock=[Diagnostics.Stopwatch]::StartNew()
    $proc=[Diagnostics.Process]::Start($psi)
    try{
        do {
            $proc.Refresh()
            if ($proc.HasExited) {throw "Early exit $($proc.ExitCode)"}
            if($clock.Elapsed.TotalSeconds -gt 15){throw 'Window timeout'}
            $window=$proc.MainWindowHandle
            [Threading.Thread]::Sleep(3)
        } until($window -ne [IntPtr]::Zero -and (($Smoke -and [WindowProbe]::Caption($window) -eq 'Ashenmere ASCII') -or [WindowProbe]::Caption($window) -like 'Ashenmere ASCII*1'))
        $startMs=$clock.Elapsed.TotalMilliseconds
        Start-Sleep -Milliseconds 450
        $proc.Refresh()
        $readyMB=$proc.WorkingSet64/1MB
        $cpu=$proc.TotalProcessorTime.TotalMilliseconds
        Start-Sleep -Milliseconds 1500
        $proc.Refresh()
        $idle=$proc.TotalProcessorTime.TotalMilliseconds-$cpu
        $latency=@()
        $size=New-Object Drawing.Rectangle
        [void][WindowProbe]::GetClientRect($window,[ref]$size)
        $root=[Windows.Automation.AutomationElement]::FromHandle($window)
        if($trial -eq 1){
            $bitmap=New-Object Drawing.Bitmap($size.Width,$size.Height)
            $graphics=[Drawing.Graphics]::FromImage($bitmap)
            $hdc=$graphics.GetHdc()
            try { if(-not [WindowProbe]::PrintWindow($window,$hdc,3)){throw 'Capture failed'} }
            finally{$graphics.ReleaseHdc($hdc);$graphics.Dispose()}
            $bitmap.Save((Join-Path $proof "$Tag.png"),[Drawing.Imaging.ImageFormat]::Png)
            $bitmap.Dispose()
            $elements=$root.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.Condition]::TrueCondition)
            $tree=foreach($element in $elements){
                $info=$element.Current
                [PSCustomObject]@{role=$info.ControlType.ProgrammaticName;name=$info.Name;focusable=$info.IsKeyboardFocusable;enabled=$info.IsEnabled}
            }
            ConvertTo-Json -InputObject @($tree) -Depth 4 | Set-Content -LiteralPath (Join-Path $proof "$Tag-uia.json") -Encoding UTF8
            $proc.Modules | ForEach-Object { if($_.FileName -eq $exe){"Application / $($_.ModuleName)"}elseif($_.FileName.StartsWith($env:WINDIR,[StringComparison]::OrdinalIgnoreCase)){"Windows / $($_.ModuleName)"}else{"Other / $($_.ModuleName)"} } | Sort-Object -Unique | Set-Content -LiteralPath (Join-Path $proof "$Tag-modules.txt") -Encoding UTF8
        }
        if ($Smoke) {
            if ($Photo) {
                foreach($label in 'Compare','Original','ASCII','Output','TXT','PNG','Appearance','Reset settings'){
                    $elements=$root.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.Condition]::TrueCondition)
                    $element=$elements | Where-Object {$_.Current.Name -eq $label -and $_.Current.ControlType -eq [Windows.Automation.ControlType]::Button} | Select-Object -First 1
                    if(!$element -or !$element.Current.IsEnabled){throw "Missing or disabled $label control"}
                    $patterns=@($element.GetSupportedPatterns() | ForEach-Object {$_.ProgrammaticName})
                    "$label patterns $patterns"
                    if($patterns -contains 'InvokePatternIdentifiers.Pattern') {
                        $element.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
                    } elseif($patterns -contains 'TogglePatternIdentifiers.Pattern') {
                        $element.GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern).Toggle()
                    } elseif($patterns -contains 'SelectionItemPatternIdentifiers.Pattern') {
                        $element.GetCurrentPattern([Windows.Automation.SelectionItemPattern]::Pattern).Select()
                    } else {throw "Missing activation for $label"}
                    Start-Sleep -Milliseconds 180
                    "Invoked $label through Windows UI Automation"
                    if($label -eq 'Compare') {
                        $bitmap=New-Object Drawing.Bitmap($size.Width,$size.Height)
                        $graphics=[Drawing.Graphics]::FromImage($bitmap)
                        $hdc=$graphics.GetHdc()
                        try{[void][WindowProbe]::PrintWindow($window,$hdc,3)}
                        finally{$graphics.ReleaseHdc($hdc);$graphics.Dispose()}
                        $bitmap.Save((Join-Path $proof "$Tag-compare.png"),[Drawing.Imaging.ImageFormat]::Png)
                        $bitmap.Dispose()
                    }
                }
            }
        } else {
        foreach($i in 1..$Steps){
            $last=[WindowProbe]::Caption($window)
            $vk=117+(($i-1)%2)
            $scan=64+(($i-1)%2)
            $clock.Restart()
            [void][WindowProbe]::PostMessage($window,256,$vk,1+($scan -shl 16))
            [void][WindowProbe]::PostMessage($window,257,$vk,1+($scan -shl 16)-1073741824)
            while([WindowProbe]::Caption($window) -eq $last -and $clock.ElapsedMilliseconds -lt 2500){[Threading.Thread]::Sleep(1)}
            if($clock.ElapsedMilliseconds -ge 2500){throw "No acknowledgement for step $i"}
            $latency+=[Math]::Round($clock.Elapsed.TotalMilliseconds,2)
            Start-Sleep -Milliseconds 50
        }
        }
        $proc.Refresh()
        $records+=[PSCustomObject]@{trial=$trial;start_ms=[Math]::Round($startMs,2);size="$($size.Width)x$($size.Height)";working_set_MiB=[Math]::Round($readyMB,2);peak_working_set_MiB=[Math]::Round($proc.PeakWorkingSet64/1MB,2);idle_cpu_ms_1500=$idle;latency_ms=$latency;last_caption=[WindowProbe]::Caption($window)}
    }finally{
        if(-not $proc.HasExited){
            [void]$proc.CloseMainWindow()
            if(-not $proc.WaitForExit(5000)){$proc.Kill();throw 'Close timeout'}
        }
        $proc.Dispose()
    }
}
ConvertTo-Json -InputObject $records -Depth 4 | Set-Content -LiteralPath (Join-Path $proof "$Tag.json") -Encoding UTF8
$records | Format-Table trial,start_ms,working_set_MiB,peak_working_set_MiB,idle_cpu_ms_1500,last_caption
