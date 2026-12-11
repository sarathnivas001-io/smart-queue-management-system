[CmdletBinding()]
param([string]$WslDistro='Ubuntu')
$ErrorActionPreference='Stop'
$root=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$file=Join-Path $root '.local\owned-processes.json'
if (-not (Test-Path $file)) { Write-Host 'No task-owned monitoring process record exists.'; return }
$state=Get-Content -LiteralPath $file -Raw | ConvertFrom-Json
function Invoke-WslBash([string]$script) { $b64=[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($script)); $out=& wsl.exe -d $WslDistro -- bash -lc "printf '%s' '$b64' | base64 -d | bash" 2>&1; if ($LASTEXITCODE -ne 0) { throw "WSL cleanup failed ($LASTEXITCODE): $out" }; ($out -join "`n").Trim() }
$errors=@()
$grafanaStopped=$false
if ($state.grafana) {
    try {
        $p=Get-Process -Id ([int]$state.grafana.pid) -ErrorAction Stop
        $samePath=[IO.Path]::GetFullPath($p.Path) -eq [IO.Path]::GetFullPath([string]$state.grafana.path)
        $sameStart=[math]::Abs(($p.StartTime.ToUniversalTime()-[DateTimeOffset]::Parse([string]$state.grafana.startUtc).UtcDateTime).TotalSeconds) -lt 2
        if (-not ($samePath -and $sameStart)) { throw 'Grafana process identity mismatch; preserved process.' }
        Stop-Process -Id $p.Id -ErrorAction Stop
        if (-not $p.WaitForExit(10000)) { throw 'Owned Grafana process did not stop within 10 seconds.' }
        $grafanaStopped=$true
        Write-Host "Stopped owned Windows Grafana PID $($p.Id)."
    } catch { if ($_.Exception.Message -notmatch 'Cannot find a process') { $errors += $_.Exception.Message } }
}
if ($state.prometheus) {
    $promPid=[int]$state.prometheus.pid
    $exe=[string]$state.prometheus.path
    $restore=[string]$state.prometheus.targetBackupBase64
    $linux=@"
set -euo pipefail
root=`$HOME/sqms-monitoring
pidfile="`$root/runtime/prometheus.pid"
pid='$promPid'
expected='$exe'
config="`$root/runtime/prometheus.yml"
if test -d "/proc/`$pid"; then
  actual=`$(readlink -f "/proc/`$pid/exe")
  cmdline=`$(tr '\0' ' ' < "/proc/`$pid/cmdline")
  case "`$cmdline" in *"--config.file=`$config"*) ;; *) echo 'Prometheus config identity mismatch'; exit 21;; esac
  test "`$actual" = "`$expected" || { echo 'Prometheus executable identity mismatch'; exit 22; }
  kill -TERM "`$pid"
  for i in `$(seq 1 20); do test ! -d "/proc/`$pid" && break; sleep 0.5; done
  test ! -d "/proc/`$pid" || { echo 'Prometheus did not stop'; exit 23; }
fi
if test -f "`$pidfile"; then recorded=`$(cat "`$pidfile"); test "`$recorded" = "`$pid" || { echo 'PID file identity mismatch'; exit 24; }; rm -- "`$pidfile"; fi
  printf '%s' '$restore' | base64 -d > "`$root/runtime/targets/development.json.restore"
mv -- "`$root/runtime/targets/development.json.restore" "`$root/runtime/targets/development.json"
"@
    try { Invoke-WslBash $linux | Out-Null; if ($promPid -gt 0) { Write-Host "Stopped owned WSL Prometheus PID $promPid and restored its original target file." } else { Write-Host 'Restored the original WSL target file after partial startup.' } } catch { $errors += $_.Exception.Message }
}
if ($errors.Count -gt 0) { throw ($errors -join "`n") }
if ($grafanaStopped -and ($state.PSObject.Properties.Name -contains 'grafanaDbExistedBefore') -and -not [bool]$state.grafanaDbExistedBefore) {
    $dbDir=[IO.Path]::GetFullPath((Join-Path $root '.local\grafana-data'))
    foreach ($leaf in @('grafana.db','grafana.db-wal','grafana.db-shm')) {
        $candidate=Join-Path $dbDir $leaf
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { Remove-Item -LiteralPath $candidate -Force }
    }
    Write-Host 'Removed only Grafana database files created by this monitoring run.'
}
Remove-Item -LiteralPath $file -Force
Write-Host 'Owned monitoring processes stopped; WSL distribution, backend, Redis, PostgreSQL and Memurai were not stopped.'
