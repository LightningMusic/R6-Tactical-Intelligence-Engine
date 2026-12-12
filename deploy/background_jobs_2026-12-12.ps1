# Unattended, uses no Claude: finishes the 2026-12-12 rollout, then prepares every number for the
# player report. Safe to re-run at any time (after a reboot too): finished steps are skipped.
#   pwsh -NoProfile -ExecutionPolicy Bypass -File deploy\background_jobs_2026-12-12.ps1
# Halts if the system SSD starts resetting (stornvme 129), as it did before the 12:27 crash.
$ErrorActionPreference = 'Continue'
$env:PYTHONIOENCODING = 'utf-8'; $env:R6_SKIP_PAUSE = '1'
$repo = Split-Path -Parent $PSScriptRoot; Set-Location $repo
$out = 'D:\R6_Archive\reports\player_report_2026-12-12'; $log = "$out\background_jobs.log"; $t0 = Get-Date
$mutex = New-Object Threading.Mutex($false, 'R6BackgroundJobs20261212')
if (-not $mutex.WaitOne(0)) { 'already running'; exit }
function Log($m) { "$(Get-Date -Format s)  $m" | Out-File -Append -Encoding utf8 $log }
function Done($n) { Test-Path "$out\step_$n.ok" }
function Mark($n) { Set-Content "$out\step_$n.ok" (Get-Date -Format s) }
function Guard {
    $r = @(Get-WinEvent -FilterHashtable @{LogName='System';ProviderName='stornvme';Id=129;StartTime=$t0} -ErrorAction SilentlyContinue).Count
    if ($r -ge 4) {
        wsl -d R6Host -u root -- pkill -f regen_server_debriefs.py
        Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.ParentProcessId -eq $script:child } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        if ($script:child) { Stop-Process -Id $script:child -Force -ErrorAction SilentlyContinue }
        Log "HALTED: the SSD reset $r times since the start. Back up C: before re-running."; exit 2
    }
}
function Run($exe, $argList, $logFile) {
    $p = Start-Process $exe -ArgumentList $argList -WindowStyle Hidden -PassThru -RedirectStandardOutput $logFile -RedirectStandardError "$logFile.err"
    $null = $p.Handle; $script:child = $p.Id
    while (-not $p.HasExited) { Start-Sleep 30; Guard }
    $script:child = $null; return $p.ExitCode
}
Log 'start'

if (-not (Done 1)) {
    $rl = '/data/fire_backfill/regen_bg.log'; $tries = 0
    do {
        $last = wsl -d R6Host -- docker exec r6-server-1 sh -c "grep -ho 'match [0-9]*: [0-9]*s' $rl 2>/dev/null | tail -1"
        $before = if ("$last" -match 'match (\d+)') { [int]$matches[1] } else { 29 }
        if ($before -le 3) { break }
        wsl -d R6Host -- docker exec -d r6-server-1 sh -c "python /data/fire_backfill/regen_server_debriefs.py --before $before >> $rl 2>&1"
        Log "debriefs: from below match $before"; Start-Sleep 60
        while (wsl -d R6Host -u root -- sh -c "ps -eo args | grep '^python /data/fire_backfill/regen' | grep -v grep") { Start-Sleep 30; Guard }
        $tries++
    } while ($tries -lt 4)
    if ($before -le 3) { Mark 1; Log 'step 1 done: all server debriefs regenerated' } else { Log "step 1 INCOMPLETE: stopped at match $before" }
}
if (-not (Done 2)) {
    $code = Run 'cmd.exe' "/c `"`"$repo\build_and_deploy.bat`"`"" "$out\build.log"
    if (Select-String -Path "$out\build.log" -Pattern 'Final Status: SUCCESS' -Quiet) { Mark 2; Log 'step 2 done: stick rebuilt' } else { Log "step 2 FAILED (exit $code): see build.log" }
}
if (-not (Done 3)) {
    $code = Run 'py.exe' '-3.12 -u scripts\decode_archive.py --out D:\R6_Archive\decoded_2026-12-12 --workers 6 D:\R6_Archive\replays' "$out\decode.log"
    if ($code -eq 0) { Mark 3; Log 'step 3 done: every replay decoded' } else { Log "step 3 FAILED (exit $code)" }
}
$code = Run 'py.exe' "-3.12 scripts\player_rounds.py D:\R6_Archive\decoded_2026-12-12 --out `"$out\rows.pkl`"" "$out\rows.log"
$code2 = Run 'py.exe' "-3.12 scripts\player_report_stats.py `"$out\rows.pkl`"" "$out\stats.txt"
Log "step 4: report numbers (exit $code, $code2)"
Log 'ALL DONE'