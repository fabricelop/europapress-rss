#requires -Version 5.1
[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][string]$RequestFile,
  [string]$RepoRoot,
  [ValidateRange(15,120)][int]$TimeoutSeconds = 90
)
# One request, no scheduled task, no installed listener, no shared Chrome.
# Real collection requires verified X authorization; never set that flag here.
$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrWhiteSpace($RepoRoot)) {
  $RepoRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
}
$root = [IO.Path]::GetFullPath($RepoRoot)
$worker = Join-Path $root 'trends\ttv3_x_on_demand.cjs'
$node = (Get-Command node.exe -ErrorAction Stop).Source
if (-not (Test-Path -LiteralPath $worker -PathType Leaf)) { throw 'V3_X_WORKER_MISSING' }
$file = Get-Item -LiteralPath $RequestFile -ErrorAction Stop
if ($file.PSIsContainer -or $file.Length -gt 8192) { throw 'V3_X_INVALID_REQUEST_FILE' }
$utf8 = New-Object Text.UTF8Encoding($false)
$raw = [IO.File]::ReadAllText($file.FullName)
$request = ConvertFrom-Json -InputObject $raw
$guid = [Guid]::Empty
if (-not [Guid]::TryParse([string]$request.request_id,[ref]$guid)) { throw 'V3_X_INVALID_REQUEST_ID' }
# Per-user exclusion. No queue polling and no lock file to leave behind.
$mutex = New-Object Threading.Mutex($false,'Local\TTActualidadV3-X-OnDemand')
$owns = $false
$proc = $null
$temp = $null
$old = @{}
$vars = @('X_AUTH_TOKEN','X_CT0','TTV3_X_WRITTEN_AUTHORIZATION_VERIFIED')
try {
  try { $owns = $mutex.WaitOne(0) } catch [Threading.AbandonedMutexException] { $owns = $true }
  if (-not $owns) {
    @{request_id=$request.request_id;state='BUSY';reason='local_worker_active'} | ConvertTo-Json -Compress
    exit 3
  }
  $temp = Join-Path ([IO.Path]::GetTempPath()) ('ttv3-x-' + [Guid]::NewGuid().ToString('N'))
  New-Item -ItemType Directory -Path $temp | Out-Null
  $inputFile = Join-Path $temp 'request.json'
  $outputFile = Join-Path $temp 'receipt.json'
  $errorFile = Join-Path $temp 'stderr.log'
  [IO.File]::WriteAllText($inputFile,$raw,$utf8)
  foreach ($name in $vars) {
    $old[$name] = [Environment]::GetEnvironmentVariable($name,'Process')
    # Preserve process overrides; otherwise use pre-existing user configuration.
    if ([string]::IsNullOrWhiteSpace($old[$name])) {
      [Environment]::SetEnvironmentVariable($name,[Environment]::GetEnvironmentVariable($name,'User'),'Process')
    }
  }
  # Reuse the existing isolated Playwright installation; restore NODE_PATH on exit.
  $old['NODE_PATH'] = [Environment]::GetEnvironmentVariable('NODE_PATH','Process')
  $existingModules = 'C:\TTiTTulares\TT-XContext\node_modules'
  if (Test-Path -LiteralPath (Join-Path $existingModules 'playwright') -PathType Container) {
    $paths = @($existingModules)
    if ($old['NODE_PATH']) { $paths += $old['NODE_PATH'] }
    [Environment]::SetEnvironmentVariable('NODE_PATH',($paths -join ';'),'Process')
  }
  $proc = Start-Process -FilePath $node -ArgumentList ('"' + $worker + '"') -WorkingDirectory $root -WindowStyle Hidden -PassThru -RedirectStandardInput $inputFile -RedirectStandardOutput $outputFile -RedirectStandardError $errorFile
  if (-not $proc.WaitForExit($TimeoutSeconds * 1000)) {
    # Only the process tree that this invocation started; never kill Chrome by name.
    if (-not $proc.HasExited) { & "$env:SystemRoot\System32\taskkill.exe" /PID $proc.Id /T /F 2>&1 | Out-Null }
    if (-not $proc.WaitForExit(5000)) { throw 'V3_X_LOCAL_CLEANUP_UNCONFIRMED' }
    @{request_id=$request.request_id;state='FAILED';reason='local_timeout'} | ConvertTo-Json -Compress
    exit 2
  }
  $result = [IO.File]::ReadAllText($outputFile,$utf8).Trim()
  if (-not $result) { throw 'V3_X_NO_RECEIPT' }
  $receipt = ConvertFrom-Json -InputObject $result
  foreach ($key in @('request_id','trend_id','identity','revision')) {
    if ([string]$receipt.$key -cne [string]$request.$key) { throw 'V3_X_RECEIPT_MISMATCH' }
  }
  # The caller receives the exact private receipt; no Git, Telegram or DB writes.
  Write-Output $result
  if ($receipt.state -in @('COMPLETE','EMPTY')) { exit 0 }
  exit 2
} finally {
  if ($proc) {
    if (-not $proc.HasExited) { & "$env:SystemRoot\System32\taskkill.exe" /PID $proc.Id /T /F 2>&1 | Out-Null }
    $proc.Dispose()
  }
  foreach ($name in $old.Keys) { [Environment]::SetEnvironmentVariable($name,$old[$name],'Process') }
  if ($temp -and (Test-Path -LiteralPath $temp)) { Remove-Item -LiteralPath $temp -Recurse -Force -ErrorAction SilentlyContinue }
  if ($owns) { $mutex.ReleaseMutex() }
  $mutex.Dispose()
}
