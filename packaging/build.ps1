<#
Builds the Windows installer: dist\KompressorSetup-<version>.exe

    powershell -ExecutionPolicy Bypass -File packaging\build.ps1 [-Python "py -3.14"]

Needs 64-bit Python 3.10 or newer and an internet connection. On the first run it fetches, into
packaging\build\: a virtual environment with PyInstaller, the FFmpeg LGPL build (ffmpeg, ffprobe and
ffplay) and, unless Inno Setup is already installed, a portable Inno Setup. Later runs reuse them.
#>
param([string]$Python = "")

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"  # the progress bar makes downloads crawl in Windows PowerShell
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$here = $PSScriptRoot
$root = Split-Path $here
$work = Join-Path $here "build"
New-Item -ItemType Directory -Force $work | Out-Null

function Invoke-Checked([string]$exe, [string[]]$arguments) {
    & $exe @arguments
    if ($LASTEXITCODE) { throw "$exe $($arguments -join ' ') failed with exit code $LASTEXITCODE" }
}

function Get-LatestAsset([string]$repo, [string]$tag, [string]$pattern) {
    $release = Invoke-RestMethod "https://api.github.com/repos/$repo/releases/$tag" -Headers @{ "User-Agent" = "kompressor-build" }
    $assets = @($release.assets | Where-Object { $_.name -match $pattern })
    if (-not $assets) { throw "No download matching $pattern in $repo" }
    return $assets
}

$version = (Select-String -Path "$root\kompressor.py" -Pattern '^__version__ = "(.+)"').Matches[0].Groups[1].Value
Write-Host "Building Kompressor $version"

# ---- 1. Python with the app's packages and PyInstaller
$venv = Join-Path $work "venv"
$py = Join-Path $venv "Scripts\python.exe"
if (-not (Test-Path $py)) {
    if ($Python) { $base = $Python -split " " }
    elseif (Get-Command py -ErrorAction SilentlyContinue) { $base = @("py", "-3") }
    else { $base = @("python") }
    $rest = @($base | Select-Object -Skip 1)
    Invoke-Checked $base[0] ($rest + @("-m", "venv", $venv))
}
Invoke-Checked $py @("-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", "$root\requirements.txt", "pyinstaller")

# ---- 2. FFmpeg: the newest release branch of the LGPL build with shared DLLs (smaller: the three tools share them)
$ffmpeg = Join-Path $work "ffmpeg"
if (-not (Test-Path "$ffmpeg\bin\ffplay.exe")) {
    $asset = Get-LatestAsset "BtbN/FFmpeg-Builds" "tags/latest" '^ffmpeg-n[\d.]+-latest-win64-lgpl-shared-[\d.]+\.zip$' |
        Sort-Object { [version]($_.name -replace '^ffmpeg-n([\d.]+)-.*', '$1') } | Select-Object -Last 1
    Write-Host "Fetching $($asset.name)"
    $zip = Join-Path $work "ffmpeg.zip"
    $unpacked = Join-Path $work "ffmpeg-unpacked"
    Invoke-WebRequest $asset.browser_download_url -OutFile $zip -UseBasicParsing
    Remove-Item $unpacked, $ffmpeg -Recurse -Force -ErrorAction SilentlyContinue
    Expand-Archive $zip $unpacked
    $top = Get-ChildItem $unpacked -Directory | Select-Object -First 1
    New-Item -ItemType Directory $ffmpeg | Out-Null
    Move-Item "$($top.FullName)\bin" "$ffmpeg\bin"
    Copy-Item "$($top.FullName)\LICENSE.txt" "$ffmpeg\bin\LICENSE.txt"
    Remove-Item $zip, $unpacked -Recurse -Force
}
if (-not (& "$ffmpeg\bin\ffmpeg.exe" -hide_banner -encoders | Select-String "libmp3lame")) {
    throw "The FFmpeg in $ffmpeg has no MP3 encoder (libmp3lame). Delete that folder to fetch it again."
}

# ---- 3. The program folder: packaging\build\dist\Kompressor
Invoke-Checked $py @("-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN",
    "--distpath", "$work\dist", "--workpath", "$work\pyinstaller", "$here\kompressor.spec")

# ---- 4. The installer: dist\KompressorSetup-<version>.exe
$iscc = @(
    (Get-Command iscc.exe -ErrorAction SilentlyContinue | ForEach-Object Source)
    "$work\innosetup\ISCC.exe"
    (Get-ChildItem "${env:ProgramFiles(x86)}\Inno Setup*\ISCC.exe", "$env:ProgramFiles\Inno Setup*\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup*\ISCC.exe" -ErrorAction SilentlyContinue | ForEach-Object FullName)
) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $iscc) {
    $asset = Get-LatestAsset "jrsoftware/issrc" "latest" '^innosetup-[\d.]+-x64\.exe$' | Select-Object -First 1
    Write-Host "Fetching $($asset.name) (portable, into $work\innosetup)"
    $setup = Join-Path $work $asset.name
    Invoke-WebRequest $asset.browser_download_url -OutFile $setup -UseBasicParsing
    $install = Start-Process $setup -Wait -PassThru -ArgumentList @(
        "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", "/PORTABLE=1", "/DIR=`"$work\innosetup`"")
    if ($install.ExitCode) { throw "Inno Setup did not install (exit code $($install.ExitCode))" }
    Remove-Item $setup
    $iscc = "$work\innosetup\ISCC.exe"
}
Invoke-Checked $iscc @("/Q", "/DAppVersion=$version", "$here\kompressor.iss")

$installer = Get-Item "$root\dist\KompressorSetup-$version.exe"
Write-Host ("Done: {0} ({1:N0} MB)" -f $installer.FullName, ($installer.Length / 1MB))
