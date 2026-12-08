# Runs MeetingScribe.exe --selftest (a --noconsole GUI binary) with a timeout and prints its report.
param(
    [Parameter(Mandatory = $true)][string]$Exe,
    [Parameter(Mandatory = $true)][string]$Report,
    [string]$Audio = "",
    [string[]]$Expect = @(),
    [string]$Models = "small,medium,large-v3",
    [int]$TimeoutMinutes = 20
)
$ErrorActionPreference = "Stop"

if (-not (Test-Path $Exe)) { throw "Executable not found: $Exe" }
Remove-Item $Report -ErrorAction SilentlyContinue

$argList = @("--selftest", "--report", "`"$Report`"", "--models", $Models)
if ($Audio -and (Test-Path $Audio)) {
    $argList += @("--audio", "`"$Audio`"")
    if ($Expect.Count -gt 0) { $argList += @("--expect") + $Expect }
} else {
    Write-Warning "No speech sample available; skipping the transcription check."
}

Write-Host "Running: $Exe $($argList -join ' ')"
$proc = Start-Process -FilePath $Exe -ArgumentList $argList -PassThru
$null = $proc.Handle  # keep a handle so ExitCode is populated
if (-not $proc.WaitForExit($TimeoutMinutes * 60 * 1000)) {
    $proc.Kill()
    throw "Self-test timed out after $TimeoutMinutes minutes"
}

$crash = Join-Path $env:LOCALAPPDATA "MeetingScribe\crash.log"
if (Test-Path $Report) {
    Get-Content $Report -Raw | Write-Host
} else {
    Write-Host "::error::Self-test wrote no report (exit code $($proc.ExitCode))."
}
if (Test-Path $crash) {
    Write-Host "----- crash.log -----"
    Get-Content $crash -Raw | Write-Host
}
if ($proc.ExitCode -ne 0) { throw "Self-test failed with exit code $($proc.ExitCode)" }
Write-Host "Self-test passed."
