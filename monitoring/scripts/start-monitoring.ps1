[CmdletBinding()]
param(
    [string]$WslDistro = 'Ubuntu',
    [int]$BackendPort = 18116,
    [int]$PrometheusPort = 9090,
    [int]$GrafanaPort = 3001,
    [string]$GrafanaExe = (Join-Path $PSScriptRoot '..\.local\grafana\bin\grafana.exe')
)
$ErrorActionPreference = 'Stop'
$monitoringRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$projectRoot = (Resolve-Path (Join-Path $monitoringRoot '..')).Path
$runtime = Join-Path $monitoringRoot '.local'
$ownershipFile = Join-Path $runtime 'owned-processes.json'
$minMemory = 2GB
Add-Type -AssemblyName System.Net.Http

if (-not ('SqmsStage122Memory' -as [type])) {
    Add-Type @'
using System; using System.Runtime.InteropServices;
public static class SqmsStage122Memory { [StructLayout(LayoutKind.Sequential)] public class M { public uint dwLength=(uint)Marshal.SizeOf(typeof(M)); public uint dwMemoryLoad; public ulong ullTotalPhys; public ulong ullAvailPhys; public ulong ullTotalPageFile; public ulong ullAvailPageFile; public ulong ullTotalVirtual; public ulong ullAvailVirtual; public ulong ullAvailExtendedVirtual; } [DllImport("kernel32.dll",SetLastError=true)] public static extern bool GlobalMemoryStatusEx([In,Out] M m); }
'@
}
function Get-AvailableBytes { $m=New-Object SqmsStage122Memory+M; if (-not [SqmsStage122Memory]::GlobalMemoryStatusEx($m)) { throw 'Unable to read host memory.' }; [uint64]$m.ullAvailPhys }
function Assert-Memory([string]$phase) { $n=Get-AvailableBytes; Write-Host ("Available memory before {0}: {1:N2} GiB" -f $phase,($n/1GB)); if ($n -lt $minMemory) { throw '2 GiB memory safety floor breached.' } }
function Invoke-WslBash([string]$script) { $b64=[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($script)); $out = & wsl.exe -d $WslDistro -- bash -lc "printf '%s' '$b64' | base64 -d | bash" 2>&1; if ($LASTEXITCODE -ne 0) { throw "WSL command failed ($LASTEXITCODE): $out" }; ($out -join "`n").Trim() }
function Assert-FreePort([int]$port) { $c=[Net.Sockets.TcpClient]::new(); try { $c.Connect('127.0.0.1',$port); throw "Port $port is already in use." } catch [Net.Sockets.SocketException] {} finally { $c.Dispose() } }
function Get-HttpStatus([string]$uri) { $client=[Net.Http.HttpClient]::new(); $client.Timeout=[TimeSpan]::FromSeconds(5); try { $response=$client.GetAsync($uri).GetAwaiter().GetResult(); return [int]$response.StatusCode } finally { $client.Dispose() } }
function Wait-Http([string]$uri,[int]$timeout=40) { $end=[DateTime]::UtcNow.AddSeconds($timeout); while ([DateTime]::UtcNow -lt $end) { Assert-Memory 'service readiness'; try { if ((Get-HttpStatus $uri) -eq 200) { return } } catch {}; Start-Sleep -Seconds 1 }; throw "Readiness timeout: $uri" }
if (Test-Path $ownershipFile) { throw 'Task-owned monitoring processes are already recorded; run stop-monitoring.ps1 before starting again.' }
if (-not (Test-Path -LiteralPath $GrafanaExe -PathType Leaf)) { throw "Grafana executable not found: $GrafanaExe" }
Assert-Memory 'startup'
Assert-FreePort $PrometheusPort; Assert-FreePort $GrafanaPort

# Discover both ends of the WSL virtual network at runtime.
$net = (Invoke-WslBash "ip -o -4 addr show dev eth0 | awk '{print `$4}' | cut -d/ -f1 | head -n1")
$gateway = (Invoke-WslBash "ip route show default | awk 'NR==1 {print `$3}'")
if ($net -notmatch '^\d{1,3}(\.\d{1,3}){3}$' -or $gateway -notmatch '^\d{1,3}(\.\d{1,3}){3}$') { throw 'Could not discover WSL and Windows gateway IPv4 addresses.' }
$wslAdapter = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop | Where-Object { $_.IPAddress -eq $gateway -and $_.InterfaceAlias -match 'WSL' })
if ($wslAdapter.Count -ne 1) { throw 'Discovered WSL gateway does not map to exactly one Windows WSL adapter.' }
$backendBase = "http://${gateway}:$BackendPort"
$backendStatus=Get-HttpStatus "$backendBase/health"
if ($backendStatus -ne 200) { throw "Isolated backend readiness failed with HTTP $backendStatus." }
$winMetricsCode=Get-HttpStatus "$backendBase/metrics"
if ($winMetricsCode -ne 403) { throw "Expected Windows-side metrics restriction HTTP 403, received $winMetricsCode." }

$grafanaHome = Split-Path (Split-Path $GrafanaExe -Parent) -Parent
$grafanaConfig = Join-Path $monitoringRoot 'grafana\grafana.ini'
$provisioning = Join-Path $monitoringRoot 'grafana\provisioning'
$dashboardRoot = Join-Path $monitoringRoot 'grafana\dashboards'
$targetBackup = Invoke-WslBash 'base64 -w0 "$HOME/sqms-monitoring/runtime/targets/development.json"'
$linuxSetup = @"
set -euo pipefail
root=`$HOME/sqms-monitoring
exe=`$root/prometheus
config=`$root/runtime/prometheus.yml
test -x "`$exe" && test -r "`$config"
test -r "`$root/runtime/rules/recording_rules.yml" && test -r "`$root/runtime/rules/alert_rules.yml"
test "`$("`$exe" --version 2>&1 | head -n1)" != ''
test -z "`$(ss -ltn '( sport = :$PrometheusPort )' | tail -n +2)"
test ! -e "`$root/runtime/prometheus.pid"
test -r "`$root/runtime/targets/development.json"
python3 -c 'import json,sys; print(json.dumps([{"targets":[sys.argv[1]+":"+sys.argv[2]],"labels":{"environment":"development","process":"backend-1","application":"sqms"}}]))' '$gateway' '$BackendPort' > "`$root/runtime/targets/development.json"
cd "`$root"
nohup "`$exe" --config.file="`$config" --web.listen-address=127.0.0.1:$PrometheusPort --web.enable-lifecycle --storage.tsdb.path="`$root/tsdb" --storage.tsdb.retention.time=7d >> "`$root/runtime/prometheus.stdout.log" 2>&1 < /dev/null &
pid=`$!
printf '%s\n' "`$pid" > "`$root/runtime/prometheus.pid"
printf '%s' "`$pid"
"@
$wslPromPath = Invoke-WslBash 'readlink -f "$HOME/sqms-monitoring/prometheus"'
$ownership = [ordered]@{
    createdUtc=[DateTime]::UtcNow.ToString('o'); distro=$WslDistro; wslIp=$net; windowsGateway=$gateway
    backend=[ordered]@{url=$backendBase; port=$BackendPort; metricsWindowsStatus=$winMetricsCode}
    prometheus=[ordered]@{pid=0; path=$wslPromPath; port=$PrometheusPort; config='runtime/prometheus.yml'; targetBackupBase64=$targetBackup}
    grafana=$null; grafanaRuntime=$null; grafanaDbExistedBefore=(Test-Path (Join-Path $runtime 'grafana-data\grafana.db'))
}
New-Item -ItemType Directory -Force -Path $runtime,(Join-Path $runtime 'grafana-data'),(Join-Path $runtime 'grafana-logs'),(Join-Path $runtime 'grafana-plugins') | Out-Null
$ownership | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $ownershipFile -Encoding utf8
try {
    $promPid = [int](Invoke-WslBash $linuxSetup)
    if ($promPid -le 1) { throw 'WSL Prometheus did not return a valid task PID.' }
    $ownership.prometheus.pid=$promPid
    $ownership | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $ownershipFile -Encoding utf8
} catch {
    & (Join-Path $PSScriptRoot 'stop-monitoring.ps1') -WslDistro $WslDistro
    throw
}

try {
    Wait-Http "http://127.0.0.1:$PrometheusPort/-/ready"
    $linuxMetrics = Invoke-WslBash "curl -sS -o /dev/null -w '%{http_code}' http://$gateway`:$BackendPort/metrics"
    if ($linuxMetrics -ne '200') { throw "WSL Prometheus host metrics access expected 200, received $linuxMetrics." }
    Assert-Memory 'Grafana startup'
    $env:GF_SERVER_HTTP_ADDR='127.0.0.1'; $env:GF_SERVER_HTTP_PORT=[string]$GrafanaPort
    $env:GF_PATHS_CONFIG=$grafanaConfig; $env:GF_PATHS_PROVISIONING=$provisioning
    $env:GF_PATHS_DATA=Join-Path $runtime 'grafana-data'; $env:GF_PATHS_LOGS=Join-Path $runtime 'grafana-logs'; $env:GF_PATHS_PLUGINS=Join-Path $runtime 'grafana-plugins'
    $env:GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH=Join-Path $dashboardRoot 'sqms-system-overview.json'
    $args=@('server','--homepath',('"'+$grafanaHome+'"'))
    $grafana=Start-Process -FilePath $GrafanaExe -ArgumentList $args -WorkingDirectory (Join-Path $monitoringRoot 'grafana') -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runtime 'grafana.stdout.log') -RedirectStandardError (Join-Path $runtime 'grafana.stderr.log')
    $ownership.grafana=[ordered]@{pid=$grafana.Id; path=(Get-Process -Id $grafana.Id).Path; startUtc=$grafana.StartTime.ToUniversalTime().ToString('o'); port=$GrafanaPort}
    $ownership | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $ownershipFile -Encoding utf8
    Wait-Http "http://127.0.0.1:$GrafanaPort/api/health"
    Write-Host "Prometheus ready through WSL: http://127.0.0.1:$PrometheusPort; Grafana ready: http://127.0.0.1:$GrafanaPort"
} catch {
    & (Join-Path $PSScriptRoot 'stop-monitoring.ps1') -WslDistro $WslDistro
    throw
} finally {
    foreach ($name in @('GF_SERVER_HTTP_ADDR','GF_SERVER_HTTP_PORT','GF_PATHS_CONFIG','GF_PATHS_PROVISIONING','GF_PATHS_DATA','GF_PATHS_LOGS','GF_PATHS_PLUGINS','GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH')) { Remove-Item "Env:\$name" -ErrorAction SilentlyContinue }
}
