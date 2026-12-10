param(
    [ValidateSet('Inspect','Capture','Click','Select','File','Restore','Close','Input','Key','Resize')][string]$Action = 'Inspect',
    [string]$Name = '', [string]$Value = '', [string]$OutputPath = '', [int]$Index = 0,
    [long]$HarnessWindowHandle = 0, [string]$ExpectedFilename = '', [int]$ProcessId = 0
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName System.Drawing
Add-Type @'
using System;
using System.Runtime.InteropServices;
public class PetroLabCapture {
  private delegate bool EnumProc(IntPtr h, IntPtr param);
  [DllImport("user32.dll")] private static extern bool EnumChildWindows(IntPtr parent, EnumProc callback, IntPtr param);
  [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr hwnd);
  [DllImport("user32.dll")] private static extern bool IsWindowEnabled(IntPtr hwnd);
  [StructLayout(LayoutKind.Sequential)] private struct ThreadInfo {
    public uint size, flags;
    public IntPtr active, focus, capture, menu, moveSize, caret;
    public RECT area;
  }
  [DllImport("user32.dll")] private static extern bool GetGUIThreadInfo(uint thread, ref ThreadInfo info);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hwnd);
  public static bool IsForegroundEdit(IntPtr dlg, IntPtr edit) {
    var info=new ThreadInfo(); info.size=(uint)Marshal.SizeOf(typeof(ThreadInfo));
    return GetForegroundWindow()==dlg && GetGUIThreadInfo(0,ref info) && info.focus==edit;
  }

  [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
  [DllImport("user32.dll",CharSet=CharSet.Unicode)] private static extern int GetClassName(IntPtr hwnd,System.Text.StringBuilder result,int n);
  [DllImport("user32.dll",CharSet=CharSet.Unicode,EntryPoint="SendMessageTimeoutW")] private static extern IntPtr ReadText(IntPtr hwnd,uint msg,UIntPtr capacity,System.Text.StringBuilder text,uint flags,uint timeout,out UIntPtr copied);
  public static string TextOf(IntPtr hwnd) {
    var text = new System.Text.StringBuilder(1024);
    UIntPtr copied;
    return ReadText(hwnd,13,(UIntPtr)1024u,text,2,500,out copied) == IntPtr.Zero ? "" : text.ToString();
  }
  public static IntPtr SaveEdit(IntPtr dlg,uint expectedPid,string file,string dest) {
    uint pid;
    if (GetWindowThreadProcessId(dlg,out pid)==0 || pid!=expectedPid) throw new Exception("Save dialog PID changed");
    var matches=new System.Collections.Generic.List<IntPtr>();
    var observed=new System.Collections.Generic.List<string>();
    string stem=System.IO.Path.GetFileNameWithoutExtension(file);
    EnumChildWindows(dlg,delegate(IntPtr hwnd,IntPtr ignored) {
      if (!IsWindowVisible(hwnd) || !IsWindowEnabled(hwnd)) return true;
      uint childPid;
      if(GetWindowThreadProcessId(hwnd,out childPid)==0 || childPid!=expectedPid) return true;
      var cls=new System.Text.StringBuilder(120); GetClassName(hwnd,cls,120);
      if(!String.Equals(cls.ToString(),"Edit",StringComparison.OrdinalIgnoreCase)) return true;
      var current=TextOf(hwnd);
      // Permit an idempotent retry only for the exact isolated QA path.
      bool match=current==file || current==stem || current==dest;
      observed.Add("visible Edit; chars="+current.Length+"; basenameMatch="+match);
      if(match) matches.Add(hwnd);
      return true;
    },IntPtr.Zero);
    if(matches.Count!=1) throw new Exception("No unique prefilled native filename (matches="+matches.Count+"): "+String.Join("; ",observed.ToArray()));
    return matches[0];
  }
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
# A micro-test can exercise this helper without building PetroLab. Bind only
# to its exact, explicit HWND and PID; production runs never pass this handle.
if ($HarnessWindowHandle) {
    $window = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$HarnessWindowHandle)
    if ($Action -ne 'File' -or -not $ProcessId -or $window.Current.ProcessId -ne $ProcessId -or $window.Current.Name -cne 'PetroLab native Save As micro-test') { throw 'Unexpected QA host window' }
}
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
    if ($ExpectedFilename) {
        # Save As only. The shell's accessible Edit:1001 may be its search box;
        # use its actual Win32 subtree and verify the prefilled name end-to-end.
        $dlgHwnd = [IntPtr]$dialog.Current.NativeWindowHandle
        try {
            $handle = [PetroLabCapture]::SaveEdit($dlgHwnd, [uint32]$ProcessId, $ExpectedFilename, $Value)
        } catch {
            $accessible = ($dialogElements | Where-Object { $_.Current.ClassName -eq 'Edit' } | ForEach-Object {
                $c=$_.Current; "id=$($c.AutomationId),name=$($c.Name),label=$($c.LabeledBy.Current.Name),enabled=$($c.IsEnabled),offscreen=$($c.IsOffscreen)"
            }) -join '; '
            throw "Save dialog '$($dialog.Current.Name)': $($_.Exception.Message); UIA edits: $accessible"
        }
        # WM_SETTEXT changed the edit's text but the common dialog still
        # saved its initial name. Enter real keystrokes in this exact QA edit
        # so the dialog sees the user-edit notifications before confirmation.
        Add-Type -AssemblyName System.Windows.Forms
        [void][PetroLabCapture]::SetForegroundWindow($dlgHwnd)
        if ([PetroLabCapture]::GetForegroundWindow() -ne $dlgHwnd) { throw 'Save dialog is not foreground' }
        # The edit's HWND can have no UIA keyboard provider; use the standard
        # English common-dialog File name access key in the verified modal.
        if (-not [PetroLabCapture]::IsForegroundEdit($dlgHwnd, $handle)) {
            [System.Windows.Forms.SendKeys]::SendWait('%n')
        }
        if (-not [PetroLabCapture]::IsForegroundEdit($dlgHwnd, $handle)) {
            throw 'Cannot confirm foreground focus of the native filename edit'
        }
        $escaped = [regex]::Replace($Value, '[+^%~(){}\[\]]', { param($match) '{' + $match.Value + '}' })
        [System.Windows.Forms.SendKeys]::SendWait('^a' + $escaped)
        if ([PetroLabCapture]::TextOf($handle) -cne $Value) { throw 'Typed save filename did not read back exactly' }
    } else {
        if (-not $edit) { throw 'File-name edit not found in Open picker' }
        $pattern = $null
        if ($edit.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$pattern)) {
            $pattern.SetValue($Value)
        } else {
            $handle = [IntPtr]$edit.Current.NativeWindowHandle
            if ($handle -eq [IntPtr]::Zero) { throw 'Filename edit has neither ValuePattern nor HWND' }
            [void][PetroLabCapture]::SendMessage($handle, 0x000C, [IntPtr]::Zero, $Value)
        }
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
