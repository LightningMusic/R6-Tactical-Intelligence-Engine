# Resumes the 2026-12-12 rollout after the PC crashed (bugcheck 0x154, NVMe resets) mid step 4.
# Halts if the system SSD starts resetting again (stornvme event 129), instead of pushing it into another crash.
$repo = Split-Path -Parent $PSScriptRoot
$dir = 'D:\R6_Archive\reports\replay_re'; $log = "$dir\finish_rollout_2026-12-12.log"; $t0 = Get-Date
function Log($m) { "$(Get-Date -Format s)  $m" | Out-File -Append -Encoding utf8 $log; "$(Get-Date -Format s)  $m" }
function Resets { @(Get-WinEvent -FilterHashtable @{LogName='System';ProviderName='stornvme';Id=129;StartTime=$t0} -ErrorAction SilentlyContinue).Count }
Log 'resume: step 4 from match 34 down'
$job = Start-Job { param($o) wsl -d R6Host -- docker exec r6-server-1 python /data/fire_backfill/regen_server_debriefs.py --before 35 2>&1 | Out-File -Append -Encoding utf8 $o } -ArgumentList "$dir\regen_server_debriefs_v3.log"
while ($job.State -eq 'Running') {
    Start-Sleep 30
    if ((Resets) -ge 4) { wsl -d R6Host -- docker restart r6-ollama-1 | Out-Null; Stop-Job $job; Log "HALTED step 4: SSD reset $(Resets) times"; exit 2 }
}
Log "step 4: server debriefs regenerated (SSD resets since resume: $(Resets))"
$env:R6_SKIP_PAUSE = '1'
cmd /c "$repo\build_and_deploy.bat" *> "$dir\build_and_deploy_rollout.log"
Log "step 5: stick rebuilt (exit $LASTEXITCODE, SSD resets since resume: $(Resets))"
Log 'done'