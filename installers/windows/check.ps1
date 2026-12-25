# Installs PicturePlayoff the way people do, and looks at the computer after each step: a first install, an update while
# the game runs, a move to another folder, uninstalling, a folder that has other files in it, and (as an administrator)
# an install for everyone.
#
#   powershell -ExecutionPolicy Bypass -File installers\windows\check.ps1 dist\PicturePlayoff-1.6.0-Windows-Setup.exe
#
# CI runs it on every release (.github/workflows/installers.yml). It needs Python, and a computer without PicturePlayoff.
param([Parameter(Mandatory = $true)] [string] $Setup)

$ErrorActionPreference = "Stop"
$Setup = (Resolve-Path $Setup).Path
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$smokeTest = Join-Path (Split-Path -Parent $here) "smoke_test.py"
$uninstallKey = "Software\Microsoft\Windows\CurrentVersion\Uninstall\PicturePlayoff"
$ports = 8431  # each start gets one of its own: Windows may hold on to the last one's for a moment

function Check([bool] $condition, [string] $message) {
  if (-not $condition) { throw "FAILED: $message" }
  Write-Host "    ok: $message"
}

function Run([string] $program, [string] $arguments) {
  # -Wait also waits for what the program starts: the uninstaller goes on in a copy of itself.
  $process = Start-Process -FilePath $program -ArgumentList $arguments -Wait -PassThru
  return $process.ExitCode
}

function Find-Rule([string] $program) {
  # Windows' own question makes rules called PicturePlayoff too, so it goes by the program.
  return Get-NetFirewallApplicationFilter -Program $program -ErrorAction SilentlyContinue |
    Get-NetFirewallRule | Where-Object { $_.DisplayName -eq "PicturePlayoff" -and $_.Action -eq "Allow" }
}

function Start-Game([string] $folder) {
  # As the shortcut does, with the demo AI, on a data folder of its own.
  $env:PICTUREPLAYOFF_PORT = [string] $script:ports
  $script:ports += 20
  $program = Join-Path $folder "python\PicturePlayoff.exe"
  $game = Start-Process -FilePath $program -ArgumentList "-I -m pictureplayoff --window --no-browser" -PassThru
  foreach ($try in 1..240) {
    try {
      Invoke-RestMethod "http://127.0.0.1:$env:PICTUREPLAYOFF_PORT/api/health" -TimeoutSec 2 | Out-Null
      return $game
    } catch { Start-Sleep -Milliseconds 250 }
  }
  throw "FAILED: the game in $folder never answered"
}

foreach ($root in "HKCU:", "HKLM:") {
  if (Test-Path "$root\Software\PicturePlayoff") {
    throw "PicturePlayoff is installed here already, and this check would replace and remove it. Uninstall it first."
  }
}

$work = Join-Path ([IO.Path]::GetTempPath()) "PicturePlayoff check"  # with a space, like many real folders
$first = Join-Path $work "My games\PicturePlayoff"
$second = Join-Path $work "Other drive\PicturePlayoff"
$startMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\PicturePlayoff.lnk"
$env:PICTUREPLAYOFF_DATA_DIR = Join-Path $work "data"
$env:PICTUREPLAYOFF_TEXT_PROVIDER = "demo"
$env:PICTUREPLAYOFF_IMAGE_PROVIDER = "demo"
$env:PICTUREPLAYOFF_UPDATE_CHECK = "0"

Write-Host "=== Install for this person, in a folder of their choice"
Check ((Run $Setup "/S /D=$first") -eq 0) "it installs without questions"
$program = Join-Path $first "python\PicturePlayoff.exe"
Check ((Get-Item $program).VersionInfo.FileDescription -eq "PicturePlayoff") "Windows calls the program PicturePlayoff"
$shell = New-Object -ComObject WScript.Shell
foreach ($link in $startMenu, (Join-Path $first "PicturePlayoff.lnk")) {
  Check ($shell.CreateShortcut($link).TargetPath -eq $program) "$link starts it"
}
$entry = Get-ItemProperty "HKCU:\$uninstallKey"
foreach ($name in "DisplayName", "DisplayVersion", "Publisher", "InstallLocation", "UninstallString", "QuietUninstallString",
                  "DisplayIcon", "VersionMajor", "VersionMinor", "EstimatedSize", "NoModify", "NoRepair") {
  Check ($null -ne $entry.$name) "Settings > Apps knows its $name ($($entry.$name))"
}
Check ($entry.InstallLocation -eq $first) "it's where it was asked to go"
python $smokeTest $first
Check ($LASTEXITCODE -eq 0) "the installed game plays"

Write-Host "=== Update it while it runs"
$game = Start-Game $first
Check ((Run $Setup "/S") -eq 0) "it updates without questions"
Check ($game.HasExited) "the running game was closed first"
Check ((Get-ItemProperty "HKCU:\$uninstallKey").InstallLocation -eq $first) "it stayed in its folder"
Check (-not (Get-ChildItem $first -Filter "*.old")) "nothing of the old version is left"
Check (Test-Path $program) "the new one is there"

Write-Host "=== Move it to another folder"
$game = Start-Game $first
Check ((Run $Setup "/S /D=$second") -eq 0) "it installs into the other folder"
Check ($game.HasExited) "the running game was closed first"
Check (-not (Test-Path $first)) "the old copy is gone"
$program = Join-Path $second "python\PicturePlayoff.exe"
Check ($shell.CreateShortcut($startMenu).TargetPath -eq $program) "the Start menu starts the new one"

Write-Host "=== Uninstall it while it runs"
$game = Start-Game $second
Check ((Run (Join-Path $second "Uninstall PicturePlayoff.exe") "/S") -eq 0) "it uninstalls without questions"
Check ($game.HasExited) "the running game was closed first"
Check (-not (Test-Path $second)) "the program is gone"
Check (-not (Test-Path $startMenu)) "so is its shortcut"
Check (-not (Test-Path "HKCU:\$uninstallKey")) "and its entry in Settings > Apps"
Check (Test-Path (Join-Path $env:PICTUREPLAYOFF_DATA_DIR "pictureplayoff.db")) "the games stay"

Write-Host "=== Install it into a folder that has other files in it"
$shared = Join-Path $work "Shared"
$mine = Join-Path $shared "python\my script.py"  # in the worst place: the program has a folder with that name too
New-Item -ItemType Directory -Force (Split-Path -Parent $mine) | Out-Null
Set-Content $mine "print('mine')"
Check ((Run $Setup "/S /D=$shared") -eq 0) "it installs"
$own = Join-Path $shared "PicturePlayoff"
Check (Test-Path (Join-Path $own "python\PicturePlayoff.exe")) "it made a folder of its own"
Check ((Run (Join-Path $own "Uninstall PicturePlayoff.exe") "/S") -eq 0) "it uninstalls"
Check (-not (Test-Path $own)) "its folder is gone"
Check (Test-Path $mine) "the other files are still there"

$me = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if ($me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  Write-Host "=== Install for everyone"
  $everyone = Join-Path $env:ProgramFiles "PicturePlayoff"
  $theirMenu = Join-Path $env:ProgramData "Microsoft\Windows\Start Menu\Programs\PicturePlayoff.lnk"
  Check ((Run $Setup "/S /AllUsers") -eq 0) "it installs for everyone"
  Check ((Get-ItemProperty "HKLM:\$uninstallKey").InstallLocation -eq $everyone) "it's in Program Files"
  Check (Test-Path $theirMenu) "it's in everyone's Start menu"
  $program = Join-Path $everyone "python\PicturePlayoff.exe"
  Check ($null -ne (Find-Rule $program)) "the firewall lets players in"
  $game = Start-Game $everyone
  Check ((Run (Join-Path $everyone "Uninstall PicturePlayoff.exe") "/S") -eq 0) "it uninstalls"
  Check ($game.HasExited) "the running game was closed first"
  Check (-not (Test-Path $everyone)) "the program is gone"
  Check (-not (Test-Path $theirMenu)) "so is its shortcut"
  Check (-not (Test-Path "HKLM:\$uninstallKey")) "and its entry in Settings > Apps"
  Check ($null -eq (Find-Rule $program)) "and its firewall rule"
} else {
  Write-Host "=== Skipped the install for everyone: it needs an administrator"
}

Remove-Item -Recurse -Force $work
Write-Host "All good."
