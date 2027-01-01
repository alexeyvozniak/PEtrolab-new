param(
    [ValidateSet('Inspect','Capture','Click','Select','File','Restore','Close','Input','Key','Resize','PasteFocus','PasteFixture')][string]$Action = 'Inspect',
    [string]$Name = '', [string]$Value = '', [string]$OutputPath = '', [int]$Index = 0,
    [int]$ProcessId = 0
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
  [DllImport("user32.dll", EntryPoint="SendMessageW")] public static extern IntPtr SelectText(IntPtr h, uint msg, IntPtr start, IntPtr end);
  [DllImport("user32.dll", EntryPoint="SendMessageW", CharSet=CharSet.Unicode)] public static extern IntPtr ReadText(IntPtr h, uint msg, IntPtr w, System.Text.StringBuilder text);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hwnd);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [StructLayout(LayoutKind.Sequential)] struct MOUSEINPUT { public int x, y; public uint data, flags, time; public UIntPtr extra; }
  [StructLayout(LayoutKind.Sequential)] struct KEYBDINPUT { public ushort key, scan; public uint flags, time; public UIntPtr extra; }
  [StructLayout(LayoutKind.Explicit)] struct UNION { [FieldOffset(0)] public MOUSEINPUT mouse; [FieldOffset(0)] public KEYBDINPUT keyboard; }
  [StructLayout(LayoutKind.Sequential)] struct INPUT { public uint type; public UNION data; }
  [DllImport("user32.dll", SetLastError=true)] static extern uint SendInput(uint count, INPUT[] inputs, int size);
  [StructLayout(LayoutKind.Sequential)] struct POINT { public int x, y; }
  [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(POINT p);
  [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr h, uint kind);
  [DllImport("user32.dll", SetLastError=true)] static extern bool SetCursorPos(int x, int y);
  public static void ClickForegroundPoint(IntPtr expected, int x, int y) {
    POINT pt = new POINT { x=x, y=y };
    if (expected==IntPtr.Zero || GetForegroundWindow()!=expected || GetAncestor(WindowFromPoint(pt),2)!=expected)
      throw new InvalidOperationException("Click target is not in the foreground PetroLab window");
    if (!SetCursorPos(x,y)) throw new InvalidOperationException("No interactive cursor: "+Marshal.GetLastWin32Error());
    INPUT[] inputs=new INPUT[2];
    inputs[0].data.mouse.flags=2; inputs[1].data.mouse.flags=4;
    if (SendInput(2,inputs,Marshal.SizeOf(typeof(INPUT)))!=2) throw new InvalidOperationException("Native cursor click unavailable");
  }
  public static void PasteToForeground(IntPtr expected) {
    if (expected == IntPtr.Zero || GetForegroundWindow() != expected) throw new InvalidOperationException("PetroLab is not foreground");
    INPUT[] inputs = new INPUT[4];
    ushort[] keys = { 0x11, 0x56, 0x56, 0x11 }; // Ctrl down, V down, V up, Ctrl up
    for (int i=0; i<inputs.Length; ++i) {
      inputs[i].type=1; inputs[i].data.keyboard.key=keys[i]; inputs[i].data.keyboard.flags=i>=2 ? 2u : 0u;
    }
    uint sent=SendInput(4,inputs,Marshal.SizeOf(typeof(INPUT)));
    if (sent!=4) throw new InvalidOperationException("SendInput delivered "+sent+"/4 keyboard events; error "+Marshal.GetLastWin32Error());
  }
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
    $dialog = $root.FindAll([System.Windows.Automation.TreeScope]::Children, $dialogCondition) | Where-Object { $_.Current.ProcessId -eq $window.Current.ProcessId } | Select-Object -First 1
    if (-not $dialog) { throw 'No native file picker found' }
    $dialogElements = $dialog.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
    $edits = $dialogElements | Where-Object { $_.Current.ClassName -eq 'Edit' }
    $edit = $edits | Where-Object { $_.Current.AutomationId -eq '1148' } | Select-Object -First 1
    # Save As can expose 1148 on the combo box instead of its child edit.
    if (-not $edit) {
        $hostControl = $dialogElements | Where-Object {
            $_.Current.AutomationId -in 'FileNameControlHost','1148' -and $_.Current.ClassName -ne 'Edit'
        } | Select-Object -First 1
        if ($hostControl) {
            $editCondition = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ClassNameProperty, 'Edit')
            $edit = $hostControl.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $editCondition)
        }
    }
    if (-not $edit -and $Name) {
        $matching = @($edits | Where-Object {
            $pattern = $null
            $_.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$pattern) -and
                $pattern.Current.Value -eq $Name
        })
        if ($matching.Count -eq 1) { $edit = $matching[0] }
    }
    if (-not $edit) { $edits | ForEach-Object { $_.Current | Select-Object Name,AutomationId }; throw 'File-name edit not found' }
    $open = $dialogElements | Where-Object { $_.Current.AutomationId -eq '1' -and $_.Current.ClassName -eq 'Button' } | Select-Object -First 1
    if (-not $open -or -not $open.Current.IsEnabled -or -not $edit.Current.IsEnabled) { throw 'File dialog controls are not ready' }
    if ($Name) {
        $handle = [IntPtr]$edit.Current.NativeWindowHandle
        if (-not $handle) { throw 'Save As filename handle unavailable' }
        # Replace the selection as an edit. WM_SETTEXT alone can leave the shell
        # using the original suggested filename even when WM_GETTEXT changed.
        [void][PetroLabCapture]::SelectText($handle, 0x00B1, [IntPtr]::Zero, [IntPtr](-1))
        [void][PetroLabCapture]::SendMessage($handle, 0x00C2, [IntPtr]1, $Value)
        Start-Sleep -Milliseconds 250
        $buffer = New-Object System.Text.StringBuilder 32768
        [void][PetroLabCapture]::ReadText($handle, 0x000D, [IntPtr]$buffer.Capacity, $buffer)
        if ($buffer.ToString() -ne $Value) { throw 'Save As did not retain the requested file name' }
        # As for Open, post the click without blocking the automation process
        # on a modal shell dialog. The caller verifies the resulting file.
        if (-not $open.Current.NativeWindowHandle -or -not [PetroLabCapture]::PostMessage(
            [IntPtr]$open.Current.NativeWindowHandle, 0x00F5, [IntPtr]::Zero, [IntPtr]::Zero
        )) { throw 'Save As button unavailable' }
        return
    }
    if (-not $open.Current.NativeWindowHandle -or -not $edit.Current.NativeWindowHandle) { throw 'File dialog controls are not ready' }
    [void][PetroLabCapture]::SendMessage([IntPtr]$edit.Current.NativeWindowHandle, 0x000C, [IntPtr]::Zero, $Value)
    if (-not [PetroLabCapture]::PostMessage([IntPtr]$open.Current.NativeWindowHandle, 0x00F5, [IntPtr]::Zero, [IntPtr]::Zero)) { throw 'File dialog did not accept click' }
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
if ($Action -in 'PasteFocus','PasteFixture') { $matches = @($matches | Where-Object { $_.Current.ControlType -eq [System.Windows.Automation.ControlType]::Edit -or (@($_.GetSupportedPatterns().Id) -contains [System.Windows.Automation.ValuePattern]::Pattern.Id) }) }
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
} elseif ($Action -eq 'PasteFocus') {
    if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or -not $env:RUNNER_TEMP -or -not $ProcessId) { throw 'Synthetic pointer requires isolated CI' }
    $hwnd=[IntPtr]$window.Current.NativeWindowHandle
    [void][PetroLabCapture]::SetForegroundWindow($hwnd)
    $pt=$element.GetClickablePoint()
    [PetroLabCapture]::ClickForegroundPoint($hwnd,[int]$pt.X,[int]$pt.Y)
} elseif ($Action -eq 'PasteFixture') {
    # Never touch the operator's clipboard. Only the expendable hosted runner,
    # and only a fixture below RUNNER_TEMP are allowed.
    if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or -not $env:RUNNER_TEMP) { throw 'Synthetic paste requires isolated CI' }
    $fixture = [IO.Path]::GetFullPath($Value)
    $rootPath = [IO.Path]::GetFullPath($env:RUNNER_TEMP).TrimEnd('\') + '\'
    if (-not $fixture.StartsWith($rootPath,[StringComparison]::OrdinalIgnoreCase) -or -not (Test-Path -LiteralPath $fixture -PathType Leaf)) { throw 'Clipboard fixture must be inside RUNNER_TEMP' }
    $text = [IO.File]::ReadAllText($fixture,[Text.Encoding]::UTF8)
    if (-not $text -or [Text.Encoding]::UTF8.GetByteCount($text) -gt 8388608) { throw 'Clipboard fixture size invalid' }
    Add-Type -AssemblyName System.Windows.Forms
    # Target the expected native top-level window AND the actual editable element.
    # A UIA SetFocus alone can succeed while a different process owns the foreground.
    $hwnd = [IntPtr]$window.Current.NativeWindowHandle
    # Do not call UIA SetFocus here: a separate physical pointer click has been
    # verified from inside the WebView, and UIA focus alone can be misleading.
    if ([PetroLabCapture]::GetForegroundWindow() -ne $hwnd) { throw 'PetroLab did not acquire the foreground; keyboard input was not sent' }
    $focused = [System.Windows.Automation.AutomationElement]::FocusedElement
    if (-not $focused -or -not [System.Windows.Automation.Automation]::Compare($element,$focused)) { throw 'The target textarea does not have native keyboard focus; keyboard input was not sent' }
    [System.Windows.Forms.Clipboard]::SetText($text,[System.Windows.Forms.TextDataFormat]::UnicodeText)
    [PetroLabCapture]::PasteToForeground($hwnd)
}
