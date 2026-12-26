# Creates ONE unified Start Menu shortcut ("Liquid Desktop Scoob") with the proper app icon
# and removes legacy separate "Liquid Desktop Widgets" / "Liquid Desktop Island" shortcuts.
param(
    [switch]$Desktop
)
$ErrorActionPreference = "Stop"
$Repo = Split-Path $PSScriptRoot -Parent
$WidgetsDir = Join-Path $Repo "desktop-widgets"
$MainPy = Join-Path $WidgetsDir "main.py"
$VenvPyw = Join-Path $Repo ".venv\Scripts\pythonw.exe"
$VenvPy = Join-Path $Repo ".venv\Scripts\python.exe"
$Ico = Join-Path $WidgetsDir "liquid.ico"

if (-not (Test-Path $Ico)) {
    if (Test-Path $VenvPy) {
        & $VenvPy (Join-Path $PSScriptRoot "make_ico.py") $Ico
    } else {
        py -3.12 (Join-Path $PSScriptRoot "make_ico.py") $Ico
    }
    if ($LASTEXITCODE -ne 0) { throw "Failed to generate liquid.ico" }
}

$Target = if (Test-Path $VenvPyw) { $VenvPyw } else { "pyw.exe" }
$ArgsStr = if (Test-Path $VenvPyw) { "`"$MainPy`"" } else { "-3.12 `"$MainPy`"" }

$Programs = [Environment]::GetFolderPath("Programs")
foreach ($old in @("Liquid Desktop Island.lnk", "Liquid Desktop Widgets.lnk")) {
    $oldPath = Join-Path $Programs $old
    if (Test-Path $oldPath) {
        Remove-Item -Force $oldPath
    }
}

$wsh = New-Object -ComObject WScript.Shell
$lnkPath = Join-Path $Programs "Liquid Desktop Scoob.lnk"
$sc = $wsh.CreateShortcut($lnkPath)
$sc.TargetPath = $Target
$sc.Arguments = $ArgsStr
$sc.WorkingDirectory = $WidgetsDir
$sc.IconLocation = "$Ico,0"
$sc.Description = "Liquid Desktop Scoob - Desktop Widgets and Dynamic Island"
$sc.Save()
Write-Output "Created Start Menu shortcut: $lnkPath"

if ($Desktop) {
    $deskPath = Join-Path ([Environment]::GetFolderPath("Desktop")) "Liquid Desktop Scoob.lnk"
    $dsc = $wsh.CreateShortcut($deskPath)
    $dsc.TargetPath = $Target
    $dsc.Arguments = $ArgsStr
    $dsc.WorkingDirectory = $WidgetsDir
    $dsc.IconLocation = "$Ico,0"
    $dsc.Description = "Liquid Desktop Scoob - Desktop Widgets and Dynamic Island"
    $dsc.Save()
    Write-Output "Created Desktop shortcut: $deskPath"
}
