# Finishes the 2026-12-12 rollout unattended, in order, logging to D:\R6_Archive\reports\replay_re\.
#   1. wait for the running server debrief regeneration to finish (never redeploy under it)
#   2. redeploy the server (shot direction + re-read fix)      3. refill the server's fire records
#   4. regenerate the server debriefs again                     5. rebuild + deploy the stick
# Safe to re-run: every step is idempotent. Start with:
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\finish_rollout_2026-12-12.ps1
$ErrorActionPreference = 'Continue'
$repo = Split-Path -Parent $PSScriptRoot
$logDir = 'D:\R6_Archive\reports\replay_re'
$log = Join-Path $logDir 'finish_rollout_2026-12-12.log'
function Log($m) { "$(Get-Date -Format s)  $m" | Tee-Object -FilePath $log -Append }
function Regen-Running { [bool](wsl -d R6Host -u root -- sh -c "ps -eo args | grep -v grep | grep regen_server_debriefs") }

Log 'start'
while (Regen-Running) { Start-Sleep 60 }
Log 'step 1: earlier regeneration finished'

# 2. redeploy -- only when the server is idle (no transcription), checked by CPU
for ($i = 0; $i -lt 120; $i++) {
    $cpu = (wsl -d R6Host -- docker stats --no-stream --format '{{.CPUPerc}}' r6-server-1) -replace '%', ''
    if ([double]$cpu -lt 20) { break }
    Start-Sleep 60
}
Push-Location $repo
cmd /c deploy\r6ctl.bat up 2>&1 | Select-String -NotMatch '(?i)key|token' | Out-File -Append $log
Log 'step 2: server redeployed'
Start-Sleep 20

# 3. refill the server's fire records with the shot-direction decoder
$vol = '/var/lib/docker/volumes/r6_data/_data/fire_backfill'
cmd /c "wsl.exe -d R6Host -u root -- sh -c ""cat > $vol/backfill_fire.py"" < ""$repo\scripts\backfill_fire.py"""
cmd /c "wsl.exe -d R6Host -u root -- sh -c ""cat > $vol/regen_server_debriefs.py"" < ""$repo\scripts\regen_server_debriefs.py"""
wsl -d R6Host -- docker exec r6-server-1 python /data/fire_backfill/backfill_fire.py --db /data/matches.db --server-db /data/server_matches.db /data/uploads 2>&1 | Out-File -Append (Join-Path $logDir 'backfill_fire_server_v3.log')
Log 'step 3: server fire records refilled'

# 4. regenerate the server debriefs (AI on CPU, ~75 min)
wsl -d R6Host -- docker exec r6-server-1 python /data/fire_backfill/regen_server_debriefs.py 2>&1 | Select-String -NotMatch '(?i)key|token' | Out-File -Append (Join-Path $logDir 'regen_server_debriefs_v3.log')
Log 'step 4: server debriefs regenerated'

# 5. rebuild + deploy the stick
$env:R6_SKIP_PAUSE = '1'
cmd /c "$repo\build_and_deploy.bat" *> (Join-Path $logDir 'build_and_deploy_rollout.log')
Log "step 5: stick rebuilt (exit $LASTEXITCODE)"
Pop-Location
Log 'done'
