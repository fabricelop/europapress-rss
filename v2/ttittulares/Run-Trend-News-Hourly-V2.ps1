# One shot at HH:00; Windows Task Scheduler owns repetition and invisibility.
# Never starts or stops the historic News editorial task or ordinary Chrome.
$ErrorActionPreference='Stop'
$root=Join-Path $env:LOCALAPPDATA 'TTActualidadTrendNewsHourly'
$code=Join-Path $root 'code'
$flag=Join-Path $root 'hourly.enabled'
if(-not (Test-Path -LiteralPath $flag)){return}
if((Get-Content -LiteralPath $flag -Raw).Trim() -ne 'TT_HOURLY_NEWS_ENABLED=YES'){return}
if(-not (Test-Path -LiteralPath (Join-Path $code 'v2\ttittulares\trend_hourly_runner_v2.py'))){throw 'HOURLY_CODE_MISSING'}
$logdir=Join-Path $root 'logs'
New-Item -ItemType Directory -Path $logdir -Force | Out-Null
$stamp=Get-Date -Format 'yyyyMMdd-HHmmss'
$py=(Get-Command py.exe -ErrorAction Stop).Source
$p=Start-Process -FilePath $py -WorkingDirectory $code -WindowStyle Hidden -Wait -PassThru `
  -ArgumentList @('-3','-m','v2.ttittulares.trend_hourly_runner_v2','--run','--root',('"'+$root+'"')) `
  -RedirectStandardOutput (Join-Path $logdir ($stamp+'.stdout.log')) `
  -RedirectStandardError (Join-Path $logdir ($stamp+'.stderr.log'))
exit $p.ExitCode
