<#
.SYNOPSIS
  Run erkit from the kit's .venv without activating it.

.DESCRIPTION
  Calls ".venv\Scripts\python.exe -m explainer_reel_kit" with all arguments and
  returns its exit code. This does not use erkit.exe, so it also works on a PC
  where erkit.exe cannot be started (see docs\guide\troubleshooting.md).

  Exit codes: the same as erkit (0 ok, 1 failed, 2 cannot start the task).
  If Python itself cannot be started, this script exits with 1 (never 0).
  If .venv is missing, it exits with 2.

  Run install.ps1 first if .venv does not exist.
  Keep this file ASCII only (Windows PowerShell 5.1).

.EXAMPLE
  .\erkit.ps1 doctor

.EXAMPLE
  .\erkit.ps1 check samples\u-value\u-value.storyboard.md
#>
$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "The kit is not installed in .venv. Run this first:" -ForegroundColor Red
    Write-Host "  powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1"
    exit 2
}

# Clear the last exit code, so a program that never started is not read as success.
$global:LASTEXITCODE = $null
try {
    & $python -m explainer_reel_kit @args
} catch {
    Write-Host ("Could not start Python in .venv: " + $_.Exception.Message) -ForegroundColor Red
    Write-Host "See docs\guide\troubleshooting.md (erkit does not start)."
    exit 1
}
$code = $LASTEXITCODE
if ($null -eq $code) {
    Write-Host "Python in .venv did not start (no exit code)." -ForegroundColor Red
    Write-Host "See docs\guide\troubleshooting.md (erkit does not start)."
    exit 1
}
exit $code
