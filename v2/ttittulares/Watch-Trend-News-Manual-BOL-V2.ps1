# Silent, lightweight poll every 2 minutes. Manual remains the default.
# Optional automation requires BOTH the explicit local marker and server flag.
# No Chrome until the original shared ticket is atomically claimed.
$ErrorActionPreference='Stop'
$root=Join-Path $env:LOCALAPPDATA 'TTActualidadTrendNewsHourly'
$enabled=Join-Path $root 'manual.enabled'
if(-not (Test-Path -LiteralPath $enabled)){return}
if((Get-Content -LiteralPath $enabled -Raw).Trim() -ne 'TT_BOL_MANUAL_ONLY=YES'){return}
$endpoint='https://ttactualidad-v2-private-test.fabricelop.workers.dev/api/trend-bulletin-machine'
$receipt=Join-Path $root 'manual-result.json'
$selectionFile=Join-Path $root 'manual-selection.json'
$ordersFile=Join-Path $root 'manual-orders.json'
$healthFile=Join-Path $root 'manual-control-status.json'
$code=Join-Path $root 'code'
$settingsFile=Join-Path $root 'settings.json'
$autoMarker=Join-Path $root 'auto.enabled'
$autoEnabled=(Test-Path -LiteralPath $autoMarker) -and ((Get-Content -LiteralPath $autoMarker -Raw).Trim() -eq 'TT_BOL_AUTO_ENABLED=YES')
if(Test-Path -LiteralPath $settingsFile){
 $settings=Get-Content -LiteralPath $settingsFile -Raw|ConvertFrom-Json
 if($settings.code_path){$code=[string]$settings.code_path}
}
function Set-BolHealth([string]$state,[string]$errorCode='',[object]$ticket=$null){
 # This private one-file status is the task's receipt. wscript returns the
 # PowerShell exit code, but a previous catch{return} disguised outages as 0.
 $data=@{checked_at=(Get-Date).ToUniversalTime().ToString('o');state=$state}
 if($errorCode){$data.error_code=$errorCode}
 if($ticket -and $ticket.request_id){$data.request_id=[string]$ticket.request_id}
 if($ticket -and $null -ne $ticket.selected_count){$data.selected_count=[int]$ticket.selected_count}
 [IO.File]::WriteAllText($healthFile,($data|ConvertTo-Json -Compress),(New-Object Text.UTF8Encoding($false)))
}
function Get-BolErrorCode([object]$failure){
 $exception=$failure.Exception
 if($exception.Response -and $exception.Response.StatusCode){
  return ('HTTP_'+[int]$exception.Response.StatusCode)
 }
 if($exception -is [System.Net.WebException] -and $exception.Status -eq 'Timeout'){return 'TIMEOUT'}
 if($exception.Message -match '(?i)timed? out|timeout'){return 'TIMEOUT'}
 return 'NETWORK_OR_API_ERROR'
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
if(-not $token){Set-BolHealth 'ERROR' 'GITHUB_AUTH_UNAVAILABLE';throw 'BOL_GITHUB_AUTH_UNAVAILABLE'}
$headers=@{Authorization=('Bearer '+$token);Accept='application/json'}
function Invoke-BolApi([string]$method,[object]$payload=$null){
 $params=@{Uri=$endpoint;Method=$method;Headers=$headers;TimeoutSec=18}
 if($payload){$params.Body=($payload|ConvertTo-Json -Depth 6 -Compress);$params.ContentType='application/json'}
 return Invoke-RestMethod @params
}
function Invoke-BolAuto([string[]]$Arguments){
 if(-not $autoEnabled){return}
 $python=(Get-Command py.exe -ErrorAction Stop).Source
 Push-Location -LiteralPath $code
 try{
  $output=& $python -3 -m v2.ttittulares.bol_auto_coordinator_v2 --root $root @Arguments 2>$null
  if($LASTEXITCODE -ne 0){throw 'BOL_AUTO_COORDINATOR_FAILED'}
 }finally{Pop-Location}
}
function Confirm-BolAutoOutcome([object]$finish){
 if(-not $autoEnabled -or $finish.mode -ne "auto"){return}
 $argsForAuto=@('--settle',[string]$finish.request_id)
 if($finish.result -in @('PERSISTED','RECOVERED','NO_NEWS','NO_EXPLAINED_TRENDS')){$argsForAuto+= '--success'}
 Invoke-BolAuto $argsForAuto
}
# If the final status failed to reach Cloudflare, complete it without resending
# any ChatGPT prompt, and without publishing the same bulletin twice.
if(Test-Path -LiteralPath $receipt){
 try{
  $pending=Get-Content -LiteralPath $receipt -Raw|ConvertFrom-Json
  Confirm-BolAutoOutcome $pending
  $null=Invoke-BolApi 'POST' $pending
  Remove-Item -LiteralPath $receipt -Force
 }catch{
  # An ACK may have been stored although its HTTP response was lost. Check
  # the authoritative ticket before deciding whether to retain the receipt.
  $reason=Get-BolErrorCode $_
  try{
   $known=Invoke-BolApi 'GET'
   if($known.request_id -eq $pending.request_id -and
      $known.state -in @('DONE','NO_NEWS','INCIDENT')){
    Remove-Item -LiteralPath $receipt -Force
   }else{Set-BolHealth 'FINISH_ACK_PENDING' $reason $pending;throw 'BOL_FINISH_ACK_PENDING'}
  }catch{
   if(Test-Path -LiteralPath $receipt){
    Set-BolHealth 'FINISH_ACK_PENDING' $reason $pending
    throw 'BOL_FINISH_ACK_PENDING'
   }
  }
 }
}
try{$job=Invoke-BolApi 'GET'}catch{
 Set-BolHealth 'CONTROL_UNAVAILABLE' (Get-BolErrorCode $_)
 throw 'BOL_CONTROL_UNAVAILABLE'
}
$autoCheckFailed=$false
if($autoEnabled -and $job.auto_available -eq $true -and $job.state -ne 'RUNNING'){
 try{Invoke-BolAuto @('--tick')}catch{$autoCheckFailed=$true;Set-BolHealth 'AUTO_CHECK_FAILED' 'AUTO_COORDINATOR' $job}
 try{$job=Invoke-BolApi 'GET'}catch{Set-BolHealth 'CONTROL_UNAVAILABLE' (Get-BolErrorCode $_);throw 'BOL_CONTROL_UNAVAILABLE'}
}
if($autoCheckFailed -and $job.mode -eq 'auto'){return}
if($job.mode -eq 'auto' -and (-not $autoEnabled -or $job.auto_available -ne $true)){Set-BolHealth 'AUTO_DISABLED' '' $job;return}
if(-not $autoCheckFailed){Set-BolHealth $job.state '' $job}
if($job.state -eq 'RUNNING' -and $job.started_at){
 try{
  $age=((Get-Date).ToUniversalTime()-[DateTime]::Parse($job.started_at).ToUniversalTime()).TotalMinutes
  if($age -gt 65){$null=Invoke-BolApi 'POST' @{action='expire';request_id=$job.request_id}}
 }catch{
  Set-BolHealth 'EXPIRY_UNAVAILABLE' (Get-BolErrorCode $_) $job
  throw 'BOL_EXPIRY_UNAVAILABLE'
 }
 return
}
if($job.state -ne 'QUEUED' -or -not $job.request_id -or -not $job.selected){return}
if(-not (Test-Path -LiteralPath (Join-Path $code 'v2\ttittulares\trend_hourly_runner_v2.py'))){throw 'BOL_RUNNER_NOT_INSTALLED'}
# One atomic claim per user's click. Other tabs or pollers cannot relaunch it.
try{
 $claim=Invoke-BolApi 'POST' @{action='start';request_id=$job.request_id;protocol=2}
 if($claim.state -ne 'RUNNING' -or $claim.request_id -ne $job.request_id){throw 'BOL_CLAIM_UNCONFIRMED'}
}catch{
 # No ChatGPT launch without proof of a successful atomic claim. A lost
 # response must never be mistaken for a clean task completion.
 Set-BolHealth 'CLAIM_UNCONFIRMED' (Get-BolErrorCode $_) $job
 throw 'BOL_CLAIM_UNCONFIRMED'
}
Set-BolHealth 'RUNNING' '' $job
$result='INCIDENT';$created=0;$updatedIds=@()
try{
 $utf8=New-Object Text.UTF8Encoding($false)
 $selected=ConvertTo-Json -InputObject @($job.selected) -Depth 5 -Compress
 [IO.File]::WriteAllText($selectionFile,$selected,$utf8)
 if(Test-Path -LiteralPath $ordersFile){Remove-Item -LiteralPath $ordersFile -Force}
 if($claim.orders){
  $orders=@($claim.orders)
  if($orders.Count -gt 4 -or @($orders|Where-Object {$_.ticket_id -ne $job.request_id}).Count){throw 'BOL_CONTROL_ORDER_INVALID'}
  [IO.File]::WriteAllText($ordersFile,(ConvertTo-Json -InputObject $orders -Depth 6 -Compress),$utf8)
 }
 $logs=Join-Path $root 'logs'
 New-Item -ItemType Directory -Path $logs -Force|Out-Null
 $stamp=Get-Date -Format 'yyyyMMdd-HHmmss'
 $stdout=Join-Path $logs ($stamp+'.stdout.log')
 $stderr=Join-Path $logs ($stamp+'.stderr.log')
 $python=(Get-Command py.exe -ErrorAction Stop).Source
 $runnerArgs=@('-3','-m','v2.ttittulares.trend_hourly_runner_v2','--run','--root',('"'+$root+'"'))
 if($job.evolution_enabled -eq $true){$runnerArgs+='--evolution'}
 if(Test-Path -LiteralPath $ordersFile){$runnerArgs+=@('--orders-file',('"'+$ordersFile+'"'))}
 $p=Start-Process -FilePath $python -WorkingDirectory $code -WindowStyle Hidden -Wait -PassThru `
  -ArgumentList $runnerArgs `
  -RedirectStandardOutput $stdout -RedirectStandardError $stderr
 $lines=Get-Content -LiteralPath $stdout -ErrorAction SilentlyContinue
 $last=($lines|Where-Object {$_ -match '^\{"state":'}|Select-Object -Last 1)
 if($last){
  $answer=$last|ConvertFrom-Json
  if($p.ExitCode -eq 0 -and $answer.state -in @('PERSISTED','RECOVERED','NO_NEWS','NO_EXPLAINED_TRENDS','INCIDENT')){
   $result=$answer.state;$created=[Math]::Max(0,[Math]::Min(4,[int]$answer.created))
   if($answer.updated_ids){$updatedIds=@($answer.updated_ids|Where-Object {$_ -match '^ttn2-[a-f0-9]{24}
  }
 }
}catch{}finally{
 # This private, single-purpose ticket is not an editorial artifact.
 if(Test-Path -LiteralPath $selectionFile){Remove-Item -LiteralPath $selectionFile -Force}
 if(Test-Path -LiteralPath $ordersFile){Remove-Item -LiteralPath $ordersFile -Force}
}
$finish=@{action='finish';request_id=$job.request_id;result=$result;created=$created;mode=[string]$job.mode;protocol=2;updated_ids=@($updatedIds)}
# Persist the final receipt before attempting the local counter and remote ACK.
[IO.File]::WriteAllText($receipt,($finish|ConvertTo-Json -Depth 4 -Compress),(New-Object Text.UTF8Encoding($false)))
try{
 Confirm-BolAutoOutcome $finish
 $null=Invoke-BolApi 'POST' $finish
 Remove-Item -LiteralPath $receipt -Force
 Set-BolHealth $result '' $job
}catch{
 # Retry ACK on the next watcher tick. Do not rerun the news operation.
 [IO.File]::WriteAllText($receipt,($finish|ConvertTo-Json -Depth 4 -Compress),(New-Object Text.UTF8Encoding($false)))
 Set-BolHealth 'FINISH_ACK_PENDING' (Get-BolErrorCode $_) $job
 throw 'BOL_FINISH_ACK_PENDING'
}
}|Select-Object -Unique -First 4)}
  }
 }
}catch{}finally{
 # This private, single-purpose ticket is not an editorial artifact.
 if(Test-Path -LiteralPath $selectionFile){Remove-Item -LiteralPath $selectionFile -Force}
}
$finish=@{action='finish';request_id=$job.request_id;result=$result;created=$created;mode=[string]$job.mode}
# Persist the final receipt before attempting the local counter and remote ACK.
[IO.File]::WriteAllText($receipt,($finish|ConvertTo-Json -Depth 4 -Compress),(New-Object Text.UTF8Encoding($false)))
try{
 Confirm-BolAutoOutcome $finish
 $null=Invoke-BolApi 'POST' $finish
 Remove-Item -LiteralPath $receipt -Force
 Set-BolHealth $result '' $job
}catch{
 # Retry ACK on the next watcher tick. Do not rerun the news operation.
 [IO.File]::WriteAllText($receipt,($finish|ConvertTo-Json -Depth 4 -Compress),(New-Object Text.UTF8Encoding($false)))
 Set-BolHealth 'FINISH_ACK_PENDING' (Get-BolErrorCode $_) $job
 throw 'BOL_FINISH_ACK_PENDING'
}
