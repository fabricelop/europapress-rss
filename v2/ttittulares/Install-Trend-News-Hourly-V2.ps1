<#[
  Install the manually requested BOL Trends -> News pipeline.
  Run in the user's normal Windows login (never as SYSTEM).
  Everything is hidden by wscript, including the spawned Chrome window.
  Does not stop existing jobs, Chrome, Trends, News image tasks or V1.
#>
[CmdletBinding()]
param([string]$SeedProfile='', [switch]$PrepareOnly)
$ErrorActionPreference='Stop'
$root=Join-Path $env:LOCALAPPDATA 'TTActualidadTrendNewsHourly'
$oldRoot=Join-Path $env:LOCALAPPDATA 'TTActualidadNoticiasV2'
$name='TTActualidad-TrendNews-Hourly'
$manualName='TTActualidad-TrendNews-BOL-Manual'
$oldName='TTActualidadNoticiasV2-Editorial'
$branch='feature/ttactualidad-v2-clean'
$repo='https://github.com/fabricelop/europapress-rss.git'
$user=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$git=(Get-Command git.exe -ErrorAction Stop).Source
$py=(Get-Command py.exe -ErrorAction Stop).Source
if(-not $SeedProfile){
 $SeedProfile=Join-Path $oldRoot 'AuthSeed'
 # A user-reauthenticated BOL-only seed is preferred across subsequent
 # installations. Never pick an arbitrary path from settings.json: allow only
 # one immediate child below this worker's private auth-seeds directory.
 $previousSettings=Join-Path $root 'settings.json'
 if(Test-Path -LiteralPath $previousSettings){
  try{
   $saved=Get-Content -LiteralPath $previousSettings -Raw|ConvertFrom-Json
   $privateRoot=[IO.Path]::GetFullPath((Join-Path $root 'auth-seeds')).TrimEnd('\')
   $candidate=[string]$saved.seed_profile
   if($candidate){
    $resolved=[IO.Path]::GetFullPath($candidate)
    $parent=[IO.Path]::GetDirectoryName($resolved).TrimEnd('\')
    if($parent.Equals($privateRoot,[StringComparison]::OrdinalIgnoreCase) -and
       (Test-Path -LiteralPath (Join-Path $resolved 'Local State'))){
     $SeedProfile=$resolved
    }
   }
  }catch{
   # An invalid/older settings file never overrides the original safe default.
  }
 }
}
if(-not (Test-Path -LiteralPath (Join-Path $SeedProfile 'Local State'))){throw 'HOURLY_AUTH_SEED_MISSING'}
if(-not $env:GITHUB_TOKEN -and -not $env:GH_TOKEN -and -not (Get-Command gh.exe -ErrorAction SilentlyContinue)){
 throw 'HOURLY_GITHUB_AUTH_REQUIRED'
}
$chrome=Join-Path $env:ProgramFiles 'Google\Chrome\Application\chrome.exe'
if(-not (Test-Path -LiteralPath $chrome)){throw 'HOURLY_CHROME_MISSING'}
New-Item -ItemType Directory -Path $root -Force|Out-Null
& icacls.exe $root /inheritance:r /grant:r ($user+':(OI)(CI)F')|Out-Null
if($LASTEXITCODE -ne 0){throw 'HOURLY_PRIVATE_DIR_ACL_FAILED'}
$code=Join-Path $root 'code'
$running=Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
if($running -and $running.State -eq 'Running'){throw 'BOL_WAIT_FOR_ACTIVE_HOURLY_RUN'}
# Git normally prints progress to stderr ("Cloning into...") and unittest does
# likewise. Windows PowerShell may promote those harmless lines into fatal
# NativeCommandError when the caller has ErrorActionPreference=Stop. Capture
# both streams privately while preserving actual process exit codes.
function Invoke-HourlyCommand([string]$exe,[string]$arguments,[string]$step,[string]$cwd='') {
 $stdout=Join-Path $root ('install-'+$step+'.stdout.log')
 $stderr=Join-Path $root ('install-'+$step+'.stderr.log')
 $params=@{FilePath=$exe;ArgumentList=$arguments;Wait=$true;PassThru=$true;
            WindowStyle='Hidden';RedirectStandardOutput=$stdout;RedirectStandardError=$stderr}
 if($cwd){$params.WorkingDirectory=$cwd}
 $process=Start-Process @params
 if($process.ExitCode -ne 0){throw ('HOURLY_'+$step+'_FAILED; LOG='+$stderr)}
 return (Get-Content -LiteralPath $stdout -Raw -ErrorAction SilentlyContinue)
}
$quotedCode='"'+$code.Replace('"','')+'"'
# The first hourly installation may have left local diagnostics or generated
# files in code/. Never discard or overwrite those changes. When that checkout
# is dirty, install BOL in its own fresh release directory and point only the
# new manual watcher at that immutable checkout. The old task stays disabled.
if(Test-Path -LiteralPath (Join-Path $code '.git')){
 $originalDirty=Invoke-HourlyCommand $git ('-C '+$quotedCode+' status --porcelain') 'GIT_STATUS_ORIGINAL'
 if($originalDirty.Trim()){
  $code=Join-Path $root ('code-bol-'+(Get-Date -Format 'yyyyMMddHHmmssfff'))
  $quotedCode='"'+$code.Replace('"','')+'"'
  Write-Output 'BOL_ORIGINAL_LOCAL_CHANGES_PRESERVED=YES'
 }
}
# Existing clean installation is updated by fast-forward only; any changed
# alternate directory is likewise protected from being overwritten.
if(-not (Test-Path -LiteralPath (Join-Path $code '.git'))){
 Invoke-HourlyCommand $git ('clone --filter=blob:none --sparse --depth 1 --branch '+$branch+' '+$repo+' '+$quotedCode) 'GIT_CLONE'|Out-Null
}else{
 # The existing installation may be from yesterday: update by fast-forward
 # ONLY when clean and idle, preserving private profiles, journals and tokens.
 $dirty=Invoke-HourlyCommand $git ('-C '+$quotedCode+' status --porcelain') 'GIT_STATUS'
 if($dirty.Trim()){throw 'BOL_INSTALLED_CODE_HAS_LOCAL_CHANGES'}
 Invoke-HourlyCommand $git ('-C '+$quotedCode+' pull --ff-only origin '+$branch) 'GIT_FF_ONLY'|Out-Null
}
# Safe to rerun after an interrupted clone: sparse-checkout is idempotent.
Invoke-HourlyCommand $git ('-C '+$quotedCode+' sparse-checkout set --no-cone '+
 '/v2/ttittulares/*.py /v2/ttittulares/*.ps1 /v2/ttittulares/*.vbs '+
 '/v2/ttittulares/source_catalog_v2.json /v2/ttittulares/schemas/** /v2/ttendencias/*.py') 'SPARSE_CHECKOUT'|Out-Null
foreach($path in @('v2\ttittulares\trend_hourly_runner_v2.py','v2\ttittulares\trend_hourly_contract_v2.py',
                   'v2\ttittulares\bol_auto_policy_v2.py','v2\ttittulares\bol_auto_coordinator_v2.py',
                   'v2\ttittulares\editorial_browser_v2.py','v2\ttittulares\Launch-News-Hidden.vbs',
                   'v2\ttittulares\Watch-Trend-News-Manual-BOL-V2.ps1','v2\ttittulares\radar_inv_runner_v2.py')){
 if(-not (Test-Path -LiteralPath (Join-Path $code $path))){throw 'HOURLY_RELEASE_NOT_READY'}
}
$current=(Invoke-HourlyCommand $git ('-C '+$quotedCode+' rev-parse HEAD') 'GIT_REV_PARSE').Trim()
if($current -notmatch '^[a-f0-9]{40}$'){throw 'HOURLY_PINNED_COMMIT_MISSING'}
Invoke-HourlyCommand $py '-3 -m unittest v2.ttittulares.test_trend_hourly_contract_v2' 'REGRESSION_TESTS' $code|Out-Null
if($PrepareOnly){Write-Output ('TT_HOURLY_PREPARED='+$current);return}
$settings=@{project='ttactualidad-trend-hourly-v2';seed_profile=(Resolve-Path -LiteralPath $SeedProfile).Path;
            chrome=(Resolve-Path -LiteralPath $chrome).Path;release_sha=$current;
            code_path=(Resolve-Path -LiteralPath $code).Path}|ConvertTo-Json
$utf8=New-Object Text.UTF8Encoding($false)
[IO.File]::WriteAllText((Join-Path $root 'settings.json'),$settings,$utf8)
# All own scripts are copied from the pinned release; never mutate legacy files.
foreach($nameFile in @('Run-Trend-News-Hourly-V2.ps1','Launch-News-Hidden.vbs','Watch-Trend-News-Manual-BOL-V2.ps1')){
 Copy-Item -LiteralPath (Join-Path $code ('v2\ttittulares\'+$nameFile)) -Destination (Join-Path $root $nameFile) -Force
}
[IO.File]::WriteAllText((Join-Path $root 'hourly.enabled'),'TT_HOURLY_NEWS_ENABLED=NO',$utf8)
$wscript=Join-Path $env:SystemRoot 'System32\wscript.exe'
$launcher=Join-Path $root 'Launch-News-Hidden.vbs'
$watcher=Join-Path $root 'Watch-Trend-News-Manual-BOL-V2.ps1'
$action=New-ScheduledTaskAction -Execute $wscript -Argument ('//B //Nologo "'+$launcher+'" "'+$watcher+'"')
# Reuse the existing 2-minute watcher. No second automatic task is installed.
# The explicit auto.enabled marker and the server flags are not set here.
$now=Get-Date
$first=$now.Date.AddMinutes([Math]::Floor($now.TimeOfDay.TotalMinutes/2)*2+2)
$trigger=New-ScheduledTaskTrigger -Once -At $first -RepetitionInterval (New-TimeSpan -Minutes 2) -RepetitionDuration (New-TimeSpan -Days 3650)
$principal=New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$options=New-ScheduledTaskSettingsSet -Hidden -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 45) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $manualName -Action $action -Trigger $trigger -Principal $principal -Settings $options -Force|Out-Null
$verify=Get-ScheduledTask -TaskName $manualName
if($verify.Actions.Execute -ine $wscript -or -not $verify.Settings.Hidden){throw 'HOURLY_TASK_NOT_HIDDEN'}
# Disable the old hourly news task without deleting it or stopping any jobs.
$existing=Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
if($existing){Disable-ScheduledTask -TaskName $name|Out-Null}
[IO.File]::WriteAllText((Join-Path $root 'manual.enabled'),'TT_BOL_MANUAL_ONLY=YES',$utf8)
# Retire old editorial scheduling without stopping any running old session.
# Legacy radar, Noticias controls, and photo tasks remain untouched.
$oldTask=Get-ScheduledTask -TaskName $oldName -ErrorAction SilentlyContinue
if($oldTask){Disable-ScheduledTask -TaskName $oldName|Out-Null}
$oldFlag=Join-Path $oldRoot 'editorial.enabled'
if(Test-Path -LiteralPath $oldFlag){
 $backup=Join-Path $oldRoot ('editorial.enabled.backup-'+(Get-Date -Format 'yyyyMMddHHmmss'))
 Copy-Item -LiteralPath $oldFlag -Destination $backup
 [IO.File]::WriteAllText($oldFlag,'TTN2_EDITORIAL_ENABLED=NO',$utf8)
}
Write-Output ('TT_BOL_MANUAL_INSTALLED=YES sha='+$current+' first_poll='+$first.ToString('yyyy-MM-dd HH:mm'))
Write-Output 'TT_HOURLY_AUTOMATIC_DISABLED=YES'
Write-Output 'TT_LEGACY_NEWS_EDITORIAL=DISABLED_WITHOUT_STOPPING_JOBS'
