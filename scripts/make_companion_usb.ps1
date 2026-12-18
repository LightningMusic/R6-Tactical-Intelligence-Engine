<#
.SYNOPSIS
    Puts R6 Companion on a USB stick for a teammate: the companion app, a
    portable OBS for it to drive, and ffmpeg -- all in <Drive>\R6Companion.

.DESCRIPTION
    Safe to re-run to update a stick: the app and OBS program files are
    refreshed, but the companion's own settings (data\), its OBS settings
    (OBS-Studio\config) and any recordings are left alone. Refuses to touch
    the main R6_PROJ stick.

    The sticks are found and checked by their volume labels, never trusted by
    drive letter (letters drift: the main stick has been F: and G:). The
    companion stick must be labeled R6_COMPANION; label a new one that first.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\make_companion_usb.ps1
    powershell -ExecutionPolicy Bypass -File scripts\make_companion_usb.ps1 -Drive H:
#>
param(
    # Optional: without it the stick labeled R6_COMPANION is found. With it, that drive must still carry the label.
    [string] $Drive = "",
    # The teammate's in-game name, set up now so they never see a setup screen.
    [string] $Username = "",
    [string] $ObsSource = "",
    [string] $RepoRoot = ""
)
$ErrorActionPreference = 'Stop'
$Label = 'R6_COMPANION'
# Windows PowerShell 5 doesn't have $PSScriptRoot yet while evaluating
# parameter defaults, so the repo root is worked out here instead.
if (-not $RepoRoot) { $RepoRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path) }

function Get-LabeledDrives([string] $name) {
    # Win32_LogicalDisk sees local, removable and RDP-redirected drives alike (see build_scripts\verify_usb_drive.ps1).
    @(Get-CimInstance -ClassName Win32_LogicalDisk -ErrorAction SilentlyContinue |
        Where-Object { $_.VolumeName -eq $name } | ForEach-Object { $_.DeviceID })
}

if (-not $Drive) {
    $found = @(Get-LabeledDrives $Label)          # @(): a single drive would come back as a bare string
    if ($found.Count -eq 0) { throw "No drive labeled $Label is plugged in." }
    if ($found.Count -gt 1) { throw "$($found.Count) drives are labeled $Label ($($found -join ', ')); pass -Drive to pick one." }
    $Drive = $found[0]
}
$Drive = $Drive.TrimEnd('\').TrimEnd(':') + ':'

# The same identity check the main stick gets before anything is written: the label, and a size no project stick
# exceeds, so a large disk that happens to share a letter or a name is never written to.
$check = & (Join-Path $RepoRoot 'build_scripts\verify_usb_drive.ps1') -DriveLetter $Drive.TrimEnd(':') -ExpectedLabel $Label
$status, $seenLabel, $sizeGb = "$check".Split('|')
if ($status -ne 'OK') {
    if ($seenLabel -eq 'R6_PROJ') { throw "$Drive is the main R6_PROJ stick -- refusing to make it a companion stick." }
    throw "Refusing to write to $Drive ($status): it is labeled '$seenLabel', $sizeGb GB. A companion stick is labeled $Label."
}
Write-Host "[OK] Confirmed: $Drive is $Label ($sizeGb GB)."

$exe = Join-Path $RepoRoot 'dist\R6Companion.exe'
if (-not (Test-Path $exe)) { throw "Build R6Companion.exe first (pyinstaller R6Companion.spec)." }

if (-not $ObsSource) {
    # The main stick's own portable OBS first, found by its label: its letter drifts (it was F:, then G:). A fixed
    # 'F:\OBS-Studio' threw "Cannot find drive" once F: was gone, so the companion stick stopped being updated.
    # Only when exactly one drive carries the label: two can't be told apart.
    $candidates = @()
    $main = @(Get-LabeledDrives 'R6_PROJ')
    if ($main.Count -eq 1) { $candidates += "$($main[0])\OBS-Studio" }
    if ($env:ProgramFiles) { $candidates += (Join-Path $env:ProgramFiles 'obs-studio') }
    foreach ($c in $candidates) {
        if (Test-Path -LiteralPath "$c\bin\64bit\obs64.exe") { $ObsSource = $c; break }
    }
}
if (-not $ObsSource) { throw "No OBS to copy -- pass -ObsSource <folder containing bin\64bit\obs64.exe>." }

$dest = Join-Path $Drive 'R6Companion'
foreach ($d in @($dest, "$dest\recordings", "$dest\data")) { New-Item -ItemType Directory -Force $d | Out-Null }

Write-Host "Copying OBS from $ObsSource (program files only; its settings on the stick are kept)..."
# /MIR, not /E: the program files become an exact copy, so a different OBS version is replaced rather than laid over
# the old one (2026-12-18 a mix of 32.1.1 and 32.2.2 files). config\ and portable_mode.txt are excluded, which also
# keeps /MIR from deleting them.
robocopy $ObsSource "$dest\OBS-Studio" /MIR /XD config /XF portable_mode.txt /NFL /NDL /NJH /NJS /NP /R:2 /W:2 | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Copying OBS failed (robocopy $LASTEXITCODE)." }

Copy-Item $exe "$dest\R6Companion.exe" -Force
if (-not (Test-Path "$dest\ffmpeg.exe")) { Copy-Item (Join-Path $RepoRoot 'ffmpeg.exe') "$dest\ffmpeg.exe" }
Copy-Item (Join-Path $RepoRoot 'companion\START_HERE.txt') "$dest\START_HERE.txt" -Force

# One-click launcher at the stick ROOT, so the teammate doesn't have to open the
# R6Companion folder first. Drive-letter-independent (%~dp0 = the stick root);
# written with CRLF so cmd.exe doesn't mangle it.
$launcher = "$Drive\Start R6Companion.cmd"
$launcherLines = @('@echo off', 'start "" "%~dp0R6Companion\R6Companion.exe"')
[System.IO.File]::WriteAllText($launcher, (($launcherLines -join "`r`n") + "`r`n"), [System.Text.Encoding]::ASCII)
Write-Host "[OK] Root launcher: $launcher"

if ($Username) {
    $settingsPath = "$dest\data\settings.json"
    $s = @{}
    if (Test-Path $settingsPath) {
        (Get-Content $settingsPath -Raw | ConvertFrom-Json).PSObject.Properties | ForEach-Object { $s[$_.Name] = $_.Value }
    }
    $s['username'] = $Username
    $s | ConvertTo-Json | Set-Content $settingsPath -Encoding utf8
    Write-Host "[OK] Set up for $Username."
}

$free = [math]::Round((Get-Volume -DriveLetter $Drive.TrimEnd(':')).SizeRemaining / 1GB, 1)
Write-Host "[OK] R6 Companion ready on $Drive (R6Companion\R6Companion.exe) -- $free GB free."
