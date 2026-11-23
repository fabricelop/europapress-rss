# TTActualidad V2 - corrector no destructivo de rechazos ImageGen por similitud.
# Instala SOLO tres modulos de imagen desde un commit fijado y validado.
# Nunca cierra Chrome, nunca toca editorial/V1, nunca publica contenido.
param([ValidateRange(5,60)][int]$WaitMinutes = 30)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = Join-Path $env:LOCALAPPDATA 'TTActualidadV2'
$repo = 'fabricelop/europapress-rss'
$pinned = 'a0cab9b794001f4c064d573365337702480d2c67'
$taskName = 'TTActualidadV2-Images-Auto'
$flag = Join-Path $root 'auto-images-v2.enabled'
$utf8 = New-Object System.Text.UTF8Encoding($false)
$baseline = @{
    'image_job_v2.py' = 'ad8c69566ad88b18f50e46e9a7f4b7cc4114e581'
    'image_same_chat_v2.py' = 'effbb1c64e67f981b4232b3dadede40dc90ea120'
    'image_worker_v2.py' = '0e3d95b87b1d77062e5cb1eda322180714914bf0'
}
$previousPatch = @{
    'image_job_v2.py' = '256b258424dce12b3dde88420787c3acaea9717a'
    'image_same_chat_v2.py' = '9983f4f68bab1ee5710b8a94a3ce213da6cbc9d3'
    'image_worker_v2.py' = '3cedb41a1de3860b59bfe846ab80e6380692e431'
}
$target = @{
    'image_job_v2.py' = '8776086c7bc42248d5367cae1345e36396968c2f'
    'image_same_chat_v2.py' = '6fcc9d899ba3e75f65152457df79edd92dca50bb'
    'image_worker_v2.py' = 'b92eab52e66b05c4a446adcd1ac71c7453a807c6'
}
$names = @('image_job_v2.py','image_same_chat_v2.py','image_worker_v2.py')

function Get-GitBlobSha([string]$path) {
    [byte[]]$bytes = [IO.File]::ReadAllBytes($path)
    [byte[]]$prefix = [Text.Encoding]::ASCII.GetBytes(('blob ' + $bytes.Length + [char]0))
    [byte[]]$payload = New-Object byte[] ($prefix.Length + $bytes.Length)
    [Array]::Copy($prefix, 0, $payload, 0, $prefix.Length)
    [Array]::Copy($bytes, 0, $payload, $prefix.Length, $bytes.Length)
    $sha1 = [Security.Cryptography.SHA1]::Create()
    try { return ([BitConverter]::ToString($sha1.ComputeHash($payload))).Replace('-','').ToLowerInvariant() }
    finally { $sha1.Dispose() }
}

function Image-Processes {
    @(
      Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object {
          $_.Name -match '^(python|pythonw|py)\.exe$' -and
          $_.CommandLine -and
          $_.CommandLine -match '(?i)(image_daemon_v2|image_worker_v2)\.py\b'
      }
    )
}

if (!(Test-Path -LiteralPath $root -PathType Container) -or
    !(Test-Path -LiteralPath $flag -PathType Leaf)) {
    throw 'TT_V2_IMAGE_FIX_NOT_INSTALLED_OR_FLAG_MISSING (sin cambios)'
}
$task = Get-ScheduledTask -TaskName $taskName -ErrorAction Stop
$taskWasEnabled = ($task.State -ne 'Disabled')
$flagOriginal = [IO.File]::ReadAllText($flag)
if ($flagOriginal.Trim() -notin @('TT_V2_AUTO_IMAGES_ENABLED=YES','TT_V2_AUTO_IMAGES_ENABLED=NO')) {
    throw 'TT_V2_IMAGE_FIX_UNKNOWN_FLAG (sin cambios)'
}
$flagWasEnabled = $flagOriginal.Trim() -eq 'TT_V2_AUTO_IMAGES_ENABLED=YES'
$versions = @{}
foreach ($name in $names) {
    $path = Join-Path $root $name
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) { throw ('TT_V2_IMAGE_FIX_MISSING_LOCAL=' + $name) }
    $localSha = Get-GitBlobSha $path
    if ($localSha -notin @($baseline[$name], $previousPatch[$name], $target[$name])) {
        throw ('TT_V2_IMAGE_FIX_LOCAL_MODIFIED_NO_OVERWRITE=' + $name + ' sha=' + $localSha)
    }
    $versions[$name] = $localSha
}
if (@($names | Where-Object { $versions[$_] -ne $target[$_] }).Count -eq 0) {
    Write-Host 'TT_V2_IMAGE_FIX=ALREADY_INSTALLED_AND_VERIFIED'
    Write-Host ('TT_V2_IMAGE_FIX_COMMIT=' + $pinned)
    exit 0
}

$stage = Join-Path $root ('image-guardrails-stage-' + [Guid]::NewGuid().ToString('N'))
$backup = Join-Path $root ('image-guardrails-backup-' + (Get-Date).ToString('yyyyMMdd-HHmmss'))
$replaced = New-Object 'System.Collections.Generic.List[string]'
$taskDisabledByUs = $false
$flagPaused = $false
$applied = $false
$backupCreated = $false
try {
    New-Item -ItemType Directory -Path $stage -Force | Out-Null
    $headers = @{ 'User-Agent' = 'TTActualidadV2-guardrails-safe-patch' }
    foreach ($name in $names) {
        $source = 'https://raw.githubusercontent.com/' + $repo + '/' + $pinned + '/v2/ttendencias/' + $name
        $destination = Join-Path $stage $name
        Invoke-WebRequest -Uri $source -Headers $headers -UseBasicParsing -OutFile $destination
        if ((Get-GitBlobSha $destination) -ne $target[$name]) {
            throw ('TT_V2_IMAGE_FIX_REMOTE_HASH_MISMATCH=' + $name)
        }
    }
    $py = (Get-Command py.exe -ErrorAction Stop).Source
    $paths = @($names | ForEach-Object { Join-Path $stage $_ })
    & $py -3 -m py_compile $paths
    if ($LASTEXITCODE -ne 0) { throw 'TT_V2_IMAGE_FIX_PYTHON_COMPILE_FAILED' }
    $newWorker = [IO.File]::ReadAllText((Join-Path $stage 'image_worker_v2.py'))
    $newSame = [IO.File]::ReadAllText((Join-Path $stage 'image_same_chat_v2.py'))
    $newJob = [IO.File]::ReadAllText((Join-Path $stage 'image_job_v2.py'))
    if (!$newWorker.Contains('V2_IMAGE_THIRD_PARTY_SIMILARITY_REFUSAL') -or
        !$newSame.Contains('third_party_similarity_refusal') -or
        !$newJob.Contains('TT_V2_IMAGE_SKIP_NO_RELEVANT_GAG') -or
        !$newSame.Contains('no_relevant_original_gag') -or
        !$newWorker.Contains('V2_IMAGE_NO_RELEVANT_GAG')) {
        throw 'TT_V2_IMAGE_FIX_CONTRACT_INVALID'
    }
    Write-Host ('TT_V2_IMAGE_FIX_STAGED=YES commit=' + $pinned)

    # Detener NUEVOS trabajos de imagen, sin tocar los que ya estan en curso.
    if ($taskWasEnabled) {
        Disable-ScheduledTask -TaskName $taskName | Out-Null
        $taskDisabledByUs = $true
    }
    [IO.File]::WriteAllText($flag, 'TT_V2_AUTO_IMAGES_ENABLED=NO' + [Environment]::NewLine, $utf8)
    $flagPaused = $true
    $until = (Get-Date).AddMinutes($WaitMinutes)
    Write-Host 'TT_V2_IMAGE_FIX=WAITING_FOR_ACTIVE_IMAGE_JOBS_ONLY'
    while ($true) {
        $active = @(Image-Processes)
        # Un Chrome exclusivamente de imagen puede estar cerrando su perfil.
        $imageChromes = @(Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" -ErrorAction Stop |
           Where-Object { $_.CommandLine -and
              $_.CommandLine.IndexOf($root, [StringComparison]::OrdinalIgnoreCase) -ge 0 -and
              $_.CommandLine.IndexOf('ChromeProfileImages', [StringComparison]::OrdinalIgnoreCase) -ge 0 })
        if ($active.Count -eq 0 -and $imageChromes.Count -eq 0) { break }
        if ((Get-Date) -ge $until) { throw 'TT_V2_IMAGE_FIX_DRAIN_TIMEOUT_NO_FILES_CHANGED' }
        Start-Sleep -Seconds 10
    }
    # Releer local antes del cambio: nunca pisar trabajo ajeno durante la espera.
    foreach ($name in $names) {
        if ((Get-GitBlobSha (Join-Path $root $name)) -ne $versions[$name]) {
            throw ('TT_V2_IMAGE_FIX_LOCAL_CHANGED_DURING_WAIT=' + $name)
        }
    }
    New-Item -ItemType Directory -Path $backup -Force | Out-Null
    $backupCreated = $true
    foreach ($name in $names) {
        if ($versions[$name] -eq $target[$name]) { continue }
        $dest = Join-Path $root $name
        Copy-Item -LiteralPath $dest -Destination (Join-Path $backup $name) -ErrorAction Stop
        $replacement = Join-Path $root ($name + '.guardrails-replacement')
        Copy-Item -LiteralPath (Join-Path $stage $name) -Destination $replacement -Force
        [IO.File]::Replace($replacement, $dest, (Join-Path $backup ('replaced-' + $name)))
        $replaced.Add($name)
        if ((Get-GitBlobSha $dest) -ne $target[$name]) {
            throw ('TT_V2_IMAGE_FIX_READBACK_MISMATCH=' + $name)
        }
    }
    # Revisar TODO el conjunto, incluido lo que ya estaba actualizado.
    foreach ($name in $names) {
        if ((Get-GitBlobSha (Join-Path $root $name)) -ne $target[$name]) {
            throw ('TT_V2_IMAGE_FIX_FINAL_VERIFY_FAILED=' + $name)
        }
    }
    $applied = $true
    Write-Host ('TT_V2_IMAGE_FIX_BACKUP=' + $backup)
    Write-Host ('TT_V2_IMAGE_FIX_COMMIT=' + $pinned)
    Write-Host 'TT_V2_IMAGE_FIX=INSTALLED_AND_VERIFIED'
    Write-Host 'TT_V2_IMAGE_FIX_EDITORIAL=UNTOUCHED'
    Write-Host 'TT_V2_IMAGE_FIX_PUBLICATION=NO'
}
catch {
    $failure = $_
    foreach ($name in $replaced) {
        $saved = Join-Path $backup $name
        if (Test-Path -LiteralPath $saved -PathType Leaf) {
            Copy-Item -LiteralPath $saved -Destination (Join-Path $root $name) -Force
        }
    }
    Write-Host 'TT_V2_IMAGE_FIX=ROLLED_BACK_OR_UNCHANGED'
    throw $failure
}
finally {
    # Restaurar el estado previo incluso al producirse un error o timeout.
    if ($flagPaused) { [IO.File]::WriteAllText($flag, $flagOriginal, $utf8) }
    if ($taskDisabledByUs) { Enable-ScheduledTask -TaskName $taskName | Out-Null }
    if ($applied -and $taskWasEnabled -and $flagWasEnabled) {
        Start-ScheduledTask -TaskName $taskName
        Write-Host 'TT_V2_IMAGE_FIX_DAEMON=RESTART_REQUESTED'
    } else {
        Write-Host 'TT_V2_IMAGE_FIX_DAEMON=PREVIOUS_CONFIGURATION_RESTORED'
    }
    if (Test-Path -LiteralPath $stage -PathType Container) {
        Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
    }
}