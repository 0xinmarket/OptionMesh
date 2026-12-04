param(
    [Parameter(Mandatory)] [string] $Installer,
    [string] $InstallDirectory = (Join-Path $env:TEMP ("OptionMesh Installer Smoke é " + [Guid]::NewGuid().ToString('N'))),
    [string] $UpgradeFrom = '',
    [string[]] $PreservedFiles = @(),
    [switch] $CheckIsolatedWindowsProfile,
    [switch] $RunApplicationSmoke
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
Import-Module (Join-Path $PSHOME 'Modules\Microsoft.PowerShell.Utility')

$installerPath = (Resolve-Path -LiteralPath $Installer).Path
$installPath = [IO.Path]::GetFullPath($InstallDirectory)
$tempRoot = [IO.Path]::GetFullPath($env:TEMP).TrimEnd('\')
if (-not $installPath.StartsWith($tempRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Installer smoke directory must remain under the current TEMP directory.'
}
if (Test-Path -LiteralPath $installPath) { throw 'Installer smoke directory already exists.' }

$installers = @($installerPath)
if ($UpgradeFrom) {
    $oldInstaller = (Resolve-Path -LiteralPath $UpgradeFrom).Path
    if ((Get-FileHash -LiteralPath $oldInstaller).Hash -eq (Get-FileHash -LiteralPath $installerPath).Hash) {
        throw 'Upgrade smoke requires two different installer builds.'
    }
    $installers = @($oldInstaller, $installerPath)
}
$preserved = @{}
foreach ($file in $PreservedFiles) {
    $fullPath = [IO.Path]::GetFullPath($file)
    if (-not $fullPath.StartsWith($tempRoot + '\', [StringComparison]::OrdinalIgnoreCase) -or
        $fullPath.StartsWith($installPath + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Preserved smoke files must be isolated under TEMP and outside the installation directory.'
    }
    $preserved[$fullPath] = (Get-FileHash -LiteralPath $fullPath).Hash
}
if ($CheckIsolatedWindowsProfile -and -not $UpgradeFrom) {
    throw 'Windows profile preservation requires an upgrade installer.'
}

function Assert-PreservedFiles {
    foreach ($file in $preserved.Keys) {
        if (-not (Test-Path -LiteralPath $file) -or (Get-FileHash -LiteralPath $file).Hash -ne $preserved[$file]) {
            throw 'Installer changed or deleted a preserved test profile file.'
        }
    }
}

$desktopShortcut = Join-Path ([Environment]::GetFolderPath('Desktop')) 'OptionMesh Terminal.lnk'
$startShortcut = Join-Path ([Environment]::GetFolderPath('Programs')) 'OptionMesh Terminal.lnk'
if ((Test-Path -LiteralPath $desktopShortcut) -or (Test-Path -LiteralPath $startShortcut)) {
    throw 'An existing OptionMesh shortcut is present; refusing to overwrite it during installer smoke.'
}
if (Get-Process -Name 'OptionMesh Terminal' -ErrorAction SilentlyContinue) {
    throw 'An installed OptionMesh process is running; refusing to let NSIS close it.'
}
function Get-OptionMeshRegistration {
    foreach ($registryRoot in @('HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall', 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall', 'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall')) {
        if (-not (Test-Path -LiteralPath $registryRoot)) { continue }
        foreach ($entry in Get-ChildItem -LiteralPath $registryRoot) {
            $info = Get-ItemProperty -LiteralPath $entry.PSPath
            if ($info.PSObject.Properties['DisplayName'] -and $info.DisplayName -like 'OptionMesh*') { $info }
        }
    }
}
if (Get-OptionMeshRegistration) {
    throw 'An existing OptionMesh installation is registered; refusing to replace it during smoke.'
}

if ($CheckIsolatedWindowsProfile) {
    # This mode is for the disposable Windows qualification account only.
    $profileRoot = Join-Path ([Environment]::GetFolderPath('ApplicationData')) 'OptionMesh Terminal'
    foreach ($relativePath in @('config\preferences.json', 'cache\market_state.sqlite3')) {
        $profileFile = Join-Path $profileRoot $relativePath
        if (-not (Test-Path -LiteralPath $profileFile -PathType Leaf)) {
            throw 'The isolated Windows profile must contain pre-seeded preferences and market history.'
        }
        $preserved[$profileFile] = (Get-FileHash -LiteralPath $profileFile).Hash
    }
    $preferences = Get-Content -LiteralPath (Join-Path $profileRoot 'config\preferences.json') -Raw | ConvertFrom-Json
    $training = $preferences.namespaces.training.'state-v1' | ConvertFrom-Json
    if ($preferences.namespaces.ui.'sidebar-collapsed' -cne 'true' -or
        $training.progress.'OM-00.01' -cne 'completed' -or
        $training.notes.'OM-00.01' -cne 'Legacy profile qualification note') {
        throw 'The default Windows profile is not the synthetic Academy qualification profile.'
    }
}

$appExecutable = Join-Path $installPath 'OptionMesh Terminal.exe'
$uninstaller = Join-Path $installPath 'Uninstall OptionMesh Terminal.exe'

function Install-TestBuild([string] $Build) {
    $install = Start-Process -FilePath $Build -ArgumentList @('/S', '/currentuser', "/D=$installPath") -Wait -PassThru -WindowStyle Hidden
    if ($install.ExitCode -ne 0) { throw "Installer exited with code $($install.ExitCode)." }
    foreach ($required in @($appExecutable, $uninstaller, $desktopShortcut, $startShortcut)) {
        if (-not (Test-Path -LiteralPath $required)) { throw "Installer smoke is missing $required" }
    }
    if ($Build -eq $installerPath) {
        $cliPath = Join-Path $installPath 'resources\engine\optionmesh.exe'
        if (-not (Test-Path -LiteralPath (Join-Path $installPath 'resources\agent-cli.md'))) {
            throw 'The installed agent guide is missing.'
        }
        $capabilities = & $cliPath capabilities | ConvertFrom-Json
        if ($LASTEXITCODE -ne 0 -or -not $capabilities.data.commands.status) {
            throw 'The installed command-line reader failed discovery.'
        }
    }
    $shell = New-Object -ComObject WScript.Shell
    $desktopLink = $shell.CreateShortcut($desktopShortcut)
    $startLink = $shell.CreateShortcut($startShortcut)
    if ($desktopLink.TargetPath -ne $appExecutable -or $startLink.TargetPath -ne $appExecutable) {
        throw 'Installer shortcuts do not target the installed OptionMesh executable.'
    }
    if (-not $desktopLink.IconLocation.StartsWith($appExecutable, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Desktop shortcut does not use the installed OptionMesh application icon.'
    }
    $registrations = @(Get-OptionMeshRegistration)
    if ($registrations.Count -ne 1 -or -not $registrations[0].PSObject.Properties['UninstallString'] -or
        -not $registrations[0].UninstallString.StartsWith(('"' + $uninstaller + '"'), [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Expected one OptionMesh registration targeting the staged uninstaller.'
    }
    Assert-PreservedFiles
    Write-Host "Installer stage passed: executable, shortcuts and icon valid; preserved test files: $($preserved.Count)."
}

function Uninstall-TestBuild {
    if (Test-Path -LiteralPath $uninstaller -PathType Leaf) {
        $uninstall = Start-Process -FilePath $uninstaller -ArgumentList '/S' -Wait -PassThru -WindowStyle Hidden
        if ($uninstall.ExitCode -ne 0) { throw "Uninstaller exited with code $($uninstall.ExitCode)." }
        Start-Sleep -Seconds 2
    }
    if ((Test-Path -LiteralPath $installPath) -or (Test-Path -LiteralPath $desktopShortcut) -or
        (Test-Path -LiteralPath $startShortcut) -or (Get-OptionMeshRegistration)) {
        throw 'Installer smoke cleanup was incomplete.'
    }
    Assert-PreservedFiles
}

try {
    foreach ($build in $installers) { Install-TestBuild $build }
    if ($UpgradeFrom) {
        Uninstall-TestBuild
        Install-TestBuild $installerPath
        Write-Host 'Reinstallation after upgrade passed.'
    }
    if ($RunApplicationSmoke) {
        $profileMode = @(if ($UpgradeFrom) { '--legacy-profile' })
        & node (Join-Path $PSScriptRoot 'smoke-packaged.mjs') $appExecutable @profileMode
        if ($LASTEXITCODE -ne 0) { throw 'Installed application smoke failed.' }
    }
} finally {
    Uninstall-TestBuild
}
