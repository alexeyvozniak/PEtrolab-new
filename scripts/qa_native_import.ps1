param(
    [ValidateSet('Inspect','Capture','Click','Select','File','Restore','Close','Input','Key','Resize')][string]$Action = 'Inspect',
    [string]$Name = '', [string]$Value = '', [string]$OutputPath = '', [int]$Index = 0,
    [string]$ExpectedFilename = '', [int]$ProcessId = 0
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName System.Drawing
Add-Type @'
using System;
using System.Runtime.InteropServices;
public class PetroLabCapture {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr dc, uint flags);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern IntPtr SendMessage(IntPtr h, uint msg, IntPtr w, string text);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
}
'@
$root = [System.Windows.Automation.AutomationElement]::RootElement
$condition = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ClassNameProperty, 'Tauri Window')
$window = $root.FindAll([System.Windows.Automation.TreeScope]::Children, $condition) |
    Where-Object { -not $ProcessId -or $_.Current.ProcessId -eq $ProcessId } |
    Select-Object -First 1
if (-not $window) { throw 'No Tauri window found' }
if ($Action -eq 'Close') {
    $window.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern).Close()
    return
}
if ($Action -eq 'Restore') {
    $window.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern).SetWindowVisualState([System.Windows.Automation.WindowVisualState]::Normal)
    return
}
if ($Action -eq 'Resize') {
    if ($Value -notmatch '^(\d+)x(\d+)$') { throw 'Use widthxheight' }
    $window.GetCurrentPattern([System.Windows.Automation.TransformPattern]::Pattern).Resize([double]$Matches[1], [double]$Matches[2])
    return
}
if ($Action -eq 'Capture') {
    $rect = New-Object PetroLabCapture+RECT
    $handle = [IntPtr]$window.Current.NativeWindowHandle
    [void][PetroLabCapture]::GetWindowRect($handle, [ref]$rect)
    $bitmap = New-Object System.Drawing.Bitmap(($rect.Right-$rect.Left), ($rect.Bottom-$rect.Top))
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    $dc = $graphics.GetHdc()
    try { $ok = [PetroLabCapture]::PrintWindow($handle, $dc, 2) } finally { $graphics.ReleaseHdc($dc) }
    if (-not $ok) { throw 'PrintWindow failed' }
    try { $bitmap.Save($OutputPath, [System.Drawing.Imaging.ImageFormat]::Png) }
    finally { $graphics.Dispose(); $bitmap.Dispose() }
    Write-Output $OutputPath
    return
}
if ($Action -eq 'File') {
    $dialogCondition = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ClassNameProperty, '#32770')
    # Owned modal dialogs can appear under the Tauri window rather than as
    # desktop siblings. Never act on another process's file picker.
    $dialog = $window.FindAll([System.Windows.Automation.TreeScope]::Descendants, $dialogCondition) | Where-Object { $_.Current.ProcessId -eq $window.Current.ProcessId } | Select-Object -First 1
    if (-not $dialog) {
        $dialog = $root.FindAll([System.Windows.Automation.TreeScope]::Children, $dialogCondition) | Where-Object { $_.Current.ProcessId -eq $window.Current.ProcessId } | Select-Object -First 1
    }
    if (-not $dialog) { throw "No native file picker found for PID $ProcessId" }
    $dialogElements = $dialog.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
    $edit = $dialogElements | Where-Object { $_.Current.ClassName -eq 'Edit' -and $_.Current.AutomationId -in '1148','1152' } | Select-Object -First 1
    if (-not $edit) {
        # The Windows shell may put cmb13 (1148) on the filename combo,
        # not on its nested edit. Do not select Search or address-bar edits.
        $combo = $dialogElements | Where-Object { $_.Current.AutomationId -eq '1148' } | Select-Object -First 1
        if ($combo) {
            $editCondition = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ClassNameProperty, 'Edit')
            $edit = $combo.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $editCondition)
        }
    }
    if (-not $edit -and $ExpectedFilename) {
        # The Windows 2025 runner exposes the Save As filename as Edit:1001.
        # Disambiguate it from the shell search box by the prefilled basename.
        $candidates = @($dialogElements | Where-Object {
            $vp = $null
            $_.Current.ClassName -eq 'Edit' -and $_.Current.AutomationId -eq '1001' -and
                $_.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp) -and
                ($vp.Current.Value -ceq $ExpectedFilename -or
                 $vp.Current.Value -ceq [System.IO.Path]::GetFileNameWithoutExtension($ExpectedFilename))
        })
        if ($candidates.Count -eq 1) { $edit = $candidates[0] }
    }
    if (-not $edit) {
        $ids = ($dialogElements | Where-Object { $_.Current.ClassName -in 'Edit','ComboBox','Button' } | ForEach-Object { "$($_.Current.ClassName):$($_.Current.AutomationId)" }) -join ','
        throw "Filename control not found; picker controls: $ids"
    }
    $pattern = $null
    if ($edit.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$pattern)) {
        $pattern.SetValue($Value)
    } else {
        $handle = [IntPtr]$edit.Current.NativeWindowHandle
        if ($handle -eq [IntPtr]::Zero) { throw 'Filename edit has neither ValuePattern nor HWND' }
        [void][PetroLabCapture]::SendMessage($handle, 0x000C, [IntPtr]::Zero, $Value)
    }
    $open = $dialogElements | Where-Object { $_.Current.AutomationId -eq '1' -and $_.Current.ClassName -eq 'Button' } | Select-Object -First 1
    if (-not $open -or -not $open.Current.IsEnabled) { throw 'No enabled IDOK button' }
    $handle = [IntPtr]$open.Current.NativeWindowHandle
    if ($handle -eq [IntPtr]::Zero -or -not [PetroLabCapture]::PostMessage($handle, 0x00F5, [IntPtr]::Zero, [IntPtr]::Zero)) { throw 'Unable to click file picker IDOK button' }
    return
}
$elements = $window.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition)
if ($Action -eq 'Inspect') {
    $snapshot = $elements | ForEach-Object {
        $entry = $_.Current
        if ($entry.Name) {
            $toggle = $null
            $checked = $_.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$toggle) -and
                $toggle.Current.ToggleState -eq [System.Windows.Automation.ToggleState]::On
            [PSCustomObject]@{ Name=$entry.Name; Type=$entry.ControlType.ProgrammaticName; Enabled=$entry.IsEnabled; Offscreen=$entry.IsOffscreen; Handle=$entry.NativeWindowHandle; Checked=$checked }
        }
    } | ConvertTo-Json -Depth 3
    if ($OutputPath) {
        Set-Content -LiteralPath $OutputPath -Encoding utf8 -Value $snapshot
    } else {
        Write-Output $snapshot
    }
    return
}
$matches = @($elements | Where-Object { $_.Current.Name.Trim() -eq $Name.Trim() -and $_.Current.IsEnabled })
$pattern = if ($Action -eq 'Click') { [System.Windows.Automation.InvokePattern]::Pattern } elseif ($Action -eq 'Input') { [System.Windows.Automation.ValuePattern]::Pattern } else { $null }
if ($pattern) { $matches = @($matches | Where-Object { (@($_.GetSupportedPatterns().Id) -contains $pattern.Id) -or ($Action -eq 'Click' -and @($_.GetSupportedPatterns().Id) -contains [System.Windows.Automation.TogglePattern]::Pattern.Id) }) }
if ($matches.Length -le $Index) { throw "Element not found: $Name" }
$element = $matches[$Index]
if ($Action -eq 'Click') {
    if (@($element.GetSupportedPatterns().Id) -contains [System.Windows.Automation.InvokePattern]::Pattern.Id) {
        $element.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
    } else { $element.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Toggle() }
} elseif ($Action -eq 'Select') {
    $element.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern).Expand()
    $option = $root.FindFirst([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, $Value)))
    if (-not $option) { throw "Option not found: $Value" }
    $option.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select()
} elseif ($Action -eq 'Input') {
    $element.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue($Value)
} elseif ($Action -eq 'Key') {
    Add-Type -AssemblyName System.Windows.Forms
    $element.SetFocus()
    [System.Windows.Forms.SendKeys]::SendWait($Value)
}
