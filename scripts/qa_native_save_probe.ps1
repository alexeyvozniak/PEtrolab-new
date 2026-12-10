# Standalone Windows PowerShell 5.1 probe. No PetroLab build, MSI, or user project.
param([switch]$HostMode, [string]$ProbeDirectory)
$ErrorActionPreference = 'Stop'
if ($HostMode) {
    Add-Type -AssemblyName System.Windows.Forms
    $form = New-Object System.Windows.Forms.Form
    $form.Text = 'PetroLab native Save As micro-test'
    $form.Show()
    [IO.File]::WriteAllText((Join-Path $ProbeDirectory 'hwnd'), [string]$form.Handle.ToInt64())
    $dialog = New-Object System.Windows.Forms.SaveFileDialog
    $dialog.AutoUpgradeEnabled = $true
    $dialog.Filter = 'PetroLab (*.csv)|*.csv'
    $dialog.FileName = 'ui-clean-table.csv'
    $dialog.InitialDirectory = $ProbeDirectory
    $answer = $dialog.ShowDialog($form)
    $receipt = @{answer=[string]$answer; chosen=$dialog.FileName}
    [IO.File]::WriteAllText((Join-Path $ProbeDirectory 'result.json'), ($receipt | ConvertTo-Json))
    if ($answer -ne 'OK') { throw "Dialog returned $answer" }
    $expected = Join-Path $ProbeDirectory 'AT-02-offline-example.csv'
    if ($dialog.FileName -cne $expected) { throw 'Dialog returned an unexpected path; not writing' }
    $f=[IO.File]::Open($expected,[IO.FileMode]::CreateNew)
    try { $bytes=[byte[]](49,44,50,13,10); $f.Write($bytes,0,$bytes.Length) } finally { $f.Dispose() }
    $dialog.Dispose(); $form.Dispose()
    exit 0
}
$ProbeDirectory = Join-Path ([IO.Path]::GetTempPath()) ('PetroLab-save-probe-'+[guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($ProbeDirectory)
Write-Output "Evidence: $ProbeDirectory"
$hostProcess=Start-Process powershell.exe -ArgumentList "-NoProfile -STA -File `"$PSCommandPath`" -HostMode -ProbeDirectory `"$ProbeDirectory`"" -PassThru
try {
    $ready=Join-Path $ProbeDirectory 'hwnd'
    $target=Join-Path $ProbeDirectory 'AT-02-offline-example.csv'
    $end=(Get-Date).AddSeconds(30)
    do { if(Test-Path -LiteralPath $ready){break}; Start-Sleep -Milliseconds 200 } until ((Get-Date) -ge $end)
    $owner=[long][IO.File]::ReadAllText($ready)
    $helper=Join-Path $PSScriptRoot 'qa_native_import.ps1'
    $done=$false
    do {
        try {
            & powershell.exe -NoProfile -NonInteractive -File $helper -Action File -ProcessId $hostProcess.Id -HarnessWindowHandle $owner -ExpectedFilename 'ui-clean-table.csv' -Value $target
            if ($LASTEXITCODE -ne 0) { throw "Native helper exited $LASTEXITCODE" }
            $done=$true
        } catch { $lastProblem=$_.Exception.Message; Start-Sleep -Milliseconds 300 }
    } until ($done -or (Get-Date) -ge $end)
    if (-not $done) { throw "Helper failed: $lastProblem" }
    if (-not $hostProcess.WaitForExit(12000)) { throw 'Helper returned success but the native dialog did not return' }
    $receipt=Get-Content -Raw (Join-Path $ProbeDirectory 'result.json') | ConvertFrom-Json
    if ($hostProcess.ExitCode -ne 0 -or $receipt.answer -ne 'OK' -or $receipt.chosen -cne $target) { throw ("Wrong dialog return: "+($receipt | ConvertTo-Json -Compress)) }
    if ([Convert]::ToBase64String([IO.File]::ReadAllBytes($target)) -ne 'MSwyDQo=') { throw 'Wrong output bytes' }
    Write-Output ("PASS: native Save As returned the requested path; 5 bytes; SHA256 " + (Get-FileHash $target).Hash)
} finally { if (-not $hostProcess.HasExited) { $hostProcess.Kill() } }
