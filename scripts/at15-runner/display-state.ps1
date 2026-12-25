param([int]$TargetProcessId)

Add-Type -AssemblyName System.Windows.Forms
Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class PetroLabDisplayState {
    [StructLayout(LayoutKind.Sequential)] public struct Rect {
        public int Left, Top, Right, Bottom;
    }
    [DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr handle);
    [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] public static extern bool IsZoomed(IntPtr handle);
    [DllImport("dwmapi.dll")] public static extern int DwmGetWindowAttribute(IntPtr handle, int attribute, out Rect bounds, int length);
}
'@
[void][PetroLabDisplayState]::SetProcessDpiAwarenessContext([IntPtr](-4))
$window = (Get-Process -Id $TargetProcessId -ErrorAction Stop).MainWindowHandle
if ($window -eq [IntPtr]::Zero) { throw 'PetroLab window not available.' }
$screens = @([Windows.Forms.Screen]::AllScreens | ForEach-Object {
    @{
        primary = $_.Primary; width = $_.Bounds.Width; height = $_.Bounds.Height
        workArea = @{ left = $_.WorkingArea.Left; top = $_.WorkingArea.Top; right = $_.WorkingArea.Right; bottom = $_.WorkingArea.Bottom }
    }
})
$dpi = [PetroLabDisplayState]::GetDpiForWindow($window)
if ($dpi -eq 0) { throw 'Windows did not report the window DPI.' }
$bounds = New-Object PetroLabDisplayState+Rect
$status = [PetroLabDisplayState]::DwmGetWindowAttribute($window, 9, [ref]$bounds, 16)
if ($status -ne 0) { throw 'Windows did not report the visible window frame.' }
$workArea = [Windows.Forms.Screen]::FromHandle($window).WorkingArea
$fitsWorkArea = $bounds.Left -ge $workArea.Left -and $bounds.Top -ge $workArea.Top -and
    $bounds.Right -le $workArea.Right -and $bounds.Bottom -le $workArea.Bottom
@{
    dpi = $dpi; scalePercent = $dpi / 96 * 100; screens = $screens
    window = @{ left = $bounds.Left; top = $bounds.Top; right = $bounds.Right; bottom = $bounds.Bottom }
    fitsWorkArea = $fitsWorkArea
    maximized = [PetroLabDisplayState]::IsZoomed($window)
} | ConvertTo-Json -Depth 6 -Compress
