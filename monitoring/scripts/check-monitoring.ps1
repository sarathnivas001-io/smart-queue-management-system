[CmdletBinding()]
param(
    [string]$WslDistro='Ubuntu',
    [string]$BackendUrl,
    [int]$BackendPort=18116,
    [string]$PrometheusUrl='http://127.0.0.1:9090',
    [string]$GrafanaUrl='http://127.0.0.1:3001',
    [int]$IntervalSeconds=5,
    [switch]$WatchMemory
)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Net.Http
if (-not ('SqmsStage122CheckMemory' -as [type])) { Add-Type @'
using System; using System.Runtime.InteropServices;
public static class SqmsStage122CheckMemory { [StructLayout(LayoutKind.Sequential)] public class M { public uint dwLength=(uint)Marshal.SizeOf(typeof(M)); public uint dwMemoryLoad; public ulong ullTotalPhys; public ulong ullAvailPhys; public ulong ullTotalPageFile; public ulong ullAvailPageFile; public ulong ullTotalVirtual; public ulong ullAvailVirtual; public ulong ullAvailExtendedVirtual; } [DllImport("kernel32.dll",SetLastError=true)] public static extern bool GlobalMemoryStatusEx([In,Out] M m); }
'@ }
function Get-AvailableBytes { $m=New-Object SqmsStage122CheckMemory+M; if (-not [SqmsStage122CheckMemory]::GlobalMemoryStatusEx($m)) { throw 'Unable to read available memory.' }; [uint64]$m.ullAvailPhys }
function Assert-Memory { $n=Get-AvailableBytes; Write-Host ("Available physical memory: {0:N2} GiB" -f ($n/1GB)); if ($n -lt 2GB) { throw '2 GiB memory safety floor breached; stop only task-owned processes.' } }
function Invoke-WslBash([string]$script) { $b64=[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($script)); $out=& wsl.exe -d $WslDistro -- bash -lc "printf '%s' '$b64' | base64 -d | bash" 2>&1; if ($LASTEXITCODE -ne 0) { throw "WSL check failed: $out" }; ($out -join "`n").Trim() }
function Get-HttpStatus([string]$uri) { $client=[Net.Http.HttpClient]::new(); $client.Timeout=[TimeSpan]::FromSeconds(5); try { $response=$client.GetAsync($uri).GetAwaiter().GetResult(); return [int]$response.StatusCode } finally { $client.Dispose() } }
function Invoke-HealthCheck {
    Assert-Memory
    $ownerFile=Join-Path (Resolve-Path (Join-Path $PSScriptRoot '..')).Path '.local\owned-processes.json'
    $gateway=$null
    if (Test-Path $ownerFile) { $gateway=(Get-Content -Raw $ownerFile | ConvertFrom-Json).windowsGateway }
    if (-not $BackendUrl) { if (-not $gateway) { throw 'BackendUrl is required before monitoring startup.' }; $BackendUrl="http://${gateway}:$BackendPort" }
    $health=Invoke-RestMethod -Uri "$BackendUrl/health" -TimeoutSec 5
    if (-not $gateway) { $gateway=([uri]$BackendUrl).Host }
    $winMetrics=Get-HttpStatus "$BackendUrl/metrics"
    if ($winMetrics -ne 403) { throw "Windows-side /metrics must remain restricted (expected 403, got $winMetrics)." }
    $wslMetrics=Invoke-WslBash "curl -sS -o /dev/null -w '%{http_code}' http://$gateway`:$BackendPort/metrics"
    if ($wslMetrics -ne '200') { throw "Prometheus-side metrics access expected 200, got $wslMetrics." }
    $readyStatus=Get-HttpStatus "$PrometheusUrl/-/ready"
    if ($readyStatus -ne 200) { throw "Prometheus readiness returned HTTP $readyStatus." }
    $targetData=Invoke-RestMethod -Uri "$PrometheusUrl/api/v1/targets" -TimeoutSec 5
    $target=@($targetData.data.activeTargets | Where-Object { $_.labels.job -eq 'sqms-development' })
    if ($target.Count -ne 1 -or $target[0].health -ne 'up') { throw 'Development backend target is not uniquely UP.' }
    $rules=Invoke-RestMethod -Uri "$PrometheusUrl/api/v1/rules" -TimeoutSec 5
    $recording=@($rules.data.groups | ForEach-Object { $_.rules } | Where-Object { $_.type -eq 'recording' })
    $alerts=@($rules.data.groups | ForEach-Object { $_.rules } | Where-Object { $_.type -eq 'alerting' })
    if ($recording.Count -ne 16 -or $alerts.Count -ne 20) { throw "Runtime rule counts unexpected: recording=$($recording.Count), alerts=$($alerts.Count)." }
    $unhealthyRules=@($rules.data.groups | ForEach-Object { $_.rules } | Where-Object { $_.health -ne 'ok' -or $_.lastError })
    if ($unhealthyRules.Count -gt 0) { throw "Prometheus reports $($unhealthyRules.Count) unhealthy rule(s)." }
    $grafanaHealth=Invoke-RestMethod -Uri "$GrafanaUrl/api/health" -TimeoutSec 5
    if ($grafanaHealth.database -ne 'ok') { throw 'Grafana health is not OK.' }
    if (-not $env:GF_SECURITY_ADMIN_PASSWORD) { throw 'Provide the local Grafana admin password in GF_SECURITY_ADMIN_PASSWORD for authenticated check.' }
    $basic=[Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("admin:$env:GF_SECURITY_ADMIN_PASSWORD"))
    $headers=@{Authorization="Basic $basic"}
    $ds=Invoke-RestMethod -Uri "$GrafanaUrl/api/datasources/uid/sqms-prometheus/health" -Headers $headers -TimeoutSec 5
    if ($ds.status -ne 'OK') { throw 'Grafana Prometheus datasource health is not OK.' }
    $uids=@('sqms-system-overview','sqms-http-auth','sqms-postgres-redis','sqms-websocket-realtime','sqms-order-queue')
    $count=0; $panelCounts=@{}
    foreach ($uid in $uids) { $d=Invoke-RestMethod -Uri "$GrafanaUrl/api/dashboards/uid/$uid" -Headers $headers -TimeoutSec 5; $n=@($d.dashboard.panels | Where-Object { $_.type -ne 'row' }).Count; $panelCounts[$uid]=$n; $count += $n }
    if ($count -ne 64) { throw "Expected 64 provisioned panels, found $count." }
    [pscustomobject]@{BackendHealth='PASS'; WindowsMetricsAccess='403 as configured'; WslMetricsAccess='200'; PrometheusReady=$readyStatus; ApplicationTarget='UP'; RecordingRules=$recording.Count; AlertRules=$alerts.Count; RuleGroupsHealthy='PASS'; GrafanaHealth=$grafanaHealth.database; Datasource=$ds.status; Dashboards=$uids.Count; Panels=$count; PanelCounts=$panelCounts; AvailableMemoryGiB=[math]::Round((Get-AvailableBytes)/1GB,2)} | ConvertTo-Json -Depth 5
}
if (-not $WatchMemory) { Invoke-HealthCheck; exit 0 }
if ($IntervalSeconds -lt 2 -or $IntervalSeconds -gt 30) { throw 'IntervalSeconds must be 2..30.' }
while ($true) {
    try { Assert-Memory }
    catch {
        Write-Warning 'Memory guard breached; stopping only processes recorded by stop-monitoring.ps1.'
        & (Join-Path $PSScriptRoot 'stop-monitoring.ps1') -WslDistro $WslDistro
        exit 2
    }
    Start-Sleep -Seconds $IntervalSeconds
}
