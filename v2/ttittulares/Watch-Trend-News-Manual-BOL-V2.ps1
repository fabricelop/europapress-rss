# Silent, lightweight poll every 2 minutes. Does NOT create a bulletin without
# a specific selection submitted by the V2 BOL button. No Chrome until claimed.
$ErrorActionPreference='Stop'
$root=Join-Path $env:LOCALAPPDATA 'TTActualidadTrendNewsHourly'
$enabled=Join-Path $root 'manual.enabled'
if(-not (Test-Path -LiteralPath $enabled)){return}
if((Get-Content -LiteralPath $enabled -Raw).Trim() -ne 'TT_BOL_MANUAL_ONLY=YES'){return}
$endpoint='https://ttactualidad-v2-private-test.fabricelop.workers.dev/api/trend-bulletin-machine'
$receipt=Join-Path $root 'manual-result.json'
$selectionFile=Join-Path $root 'manual-selection.json'
$code=Join-Path $root 'code'
$settingsFile=Join-Path $root 'settings.json'
if(Test-Path -LiteralPath $settingsFile){
 $settings=Get-Content -LiteralPath $settingsFile -Raw|ConvertFrom-Json
 if($settings.code_path){$code=[string]$settings.code_path}
}
$old=Get-ScheduledTask -TaskName 'TTActualidad-TrendNews-Hourly' -ErrorAction SilentlyContinue
if($old -and $old.State -eq 'Running'){return}
$token=$env:GITHUB_TOKEN
if(-not $token){$token=$env:GH_TOKEN}
if(-not $token){
 $gh=Get-Command gh.exe -ErrorAction SilentlyContinue
 if(-not $gh){throw 'BOL_GITHUB_AUTH_UNAVAILABLE'}
 $ghBin=$gh.Source
 $token=(& $ghBin auth token 2>$null | Out-String).Trim()
 if($LASTEXITCODE -ne 0){throw 'BOL_GITHUB_AUTH_UNAVAILABLE'}
}
if(-not $token){throw 'BOL_GITHUB_AUTH_UNAVAILABLE'}
$headers=@{Authorization=('Bearer '+$token);Accept='application/json'}
function Invoke-BolApi([string]$method,[object]$payload=$null){
 $params=@{Uri=$endpoint;Method=$method;Headers=$headers;TimeoutSec=18}
 if($payload){$params.Body=($payload|ConvertTo-Json -Depth 6 -Compress);$params.ContentType='application/json'}
 return Invoke-RestMethod @params
}
# If the final status failed to reach Cloudflare, complete it without resending
# any ChatGPT prompt, and without publishing the same bulletin twice.
if(Test-Path -LiteralPath $receipt){
 try{
  $pending=Get-Content -LiteralPath $receipt -Raw|ConvertFrom-Json
  $null=Invoke-BolApi 'POST' $pending
  Remove-Item -LiteralPath $receipt -Force
 }catch{return}
}
try{$job=Invoke-BolApi 'GET'}catch{return}
if($job.state -eq 'RUNNING' -and $job.started_at){
 try{
  $age=((Get-Date).ToUniversalTime()-[DateTime]::Parse($job.started_at).ToUniversalTime()).TotalMinutes
  if($age -gt 65){$null=Invoke-BolApi 'POST' @{action='expire';request_id=$job.request_id}}
 }catch{}
 return
}
if($job.state -ne 'QUEUED' -or -not $job.request_id -or -not $job.selected){return}
if(-not (Test-Path -LiteralPath (Join-Path $code 'v2\ttittulares\trend_hourly_runner_v2.py'))){throw 'BOL_RUNNER_NOT_INSTALLED'}
# One atomic claim per user's click. Other tabs or pollers cannot relaunch it.
try{$null=Invoke-BolApi 'POST' @{action='start';request_id=$job.request_id}}catch{return}
$result='INCIDENT';$created=0
try{
 $utf8=New-Object Text.UTF8Encoding($false)
 $selected=ConvertTo-Json -InputObject @($job.selected) -Depth 5 -Compress
 [IO.File]::WriteAllText($selectionFile,$selected,$utf8)
 $logs=Join-Path $root 'logs'
 New-Item -ItemType Directory -Path $logs -Force|Out-Null
 $stamp=Get-Date -Format 'yyyyMMdd-HHmmss'
 $stdout=Join-Path $logs ($stamp+'.stdout.log')
 $stderr=Join-Path $logs ($stamp+'.stderr.log')
 $python=(Get-Command py.exe -ErrorAction Stop).Source
 $p=Start-Process -FilePath $python -WorkingDirectory $code -WindowStyle Hidden -Wait -PassThru `
  -ArgumentList @('-3','-m','v2.ttittulares.trend_hourly_runner_v2','--run','--root',('"'+$root+'"')) `
  -RedirectStandardOutput $stdout -RedirectStandardError $stderr
 $lines=Get-Content -LiteralPath $stdout -ErrorAction SilentlyContinue
 $last=($lines|Where-Object {$_ -match '^\{"state":'}|Select-Object -Last 1)
 if($last){
  $answer=$last|ConvertFrom-Json
  if($p.ExitCode -eq 0 -and $answer.state -in @('PERSISTED','RECOVERED','NO_NEWS','NO_EXPLAINED_TRENDS')){
   $result=$answer.state;$created=[Math]::Max(0,[Math]::Min(4,[int]$answer.created))
  }
 }
}catch{}finally{
 # This private, single-purpose ticket is not an editorial artifact.
 if(Test-Path -LiteralPath $selectionFile){Remove-Item -LiteralPath $selectionFile -Force}
}
$finish=@{action='finish';request_id=$job.request_id;result=$result;created=$created}
try{$null=Invoke-BolApi 'POST' $finish}catch{
 # Retry ACK on the next watcher tick. Do not rerun the news operation.
 [IO.File]::WriteAllText($receipt,($finish|ConvertTo-Json -Depth 4 -Compress),(New-Object Text.UTF8Encoding($false)))
}
