param(
    [switch] $DiagnosticUnsigned,
    [switch] $PublicBeta,
    [switch] $Qualification,
    [string] $PublisherSubject = '',
    [string] $PythonExecutable = '',
    [string] $PreparedEngineDirectory = '',
    [switch] $SkipDependencyInstall,
    [switch] $SkipTests,
    [switch] $TestInstaller
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Assert-WindowsX64 {
    if (-not [Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -notmatch 'AMD64|x86') {
        throw 'OptionMesh pilot packaging supports Windows x64 only.'
    }
}

function Assert-SafeChildPath {
    param([string] $Root, [string] $Target)
    $resolvedRoot = [IO.Path]::GetFullPath($Root).TrimEnd('\')
    $resolvedTarget = [IO.Path]::GetFullPath($Target).TrimEnd('\')
    if ($resolvedTarget.Equals($resolvedRoot, [StringComparison]::OrdinalIgnoreCase) -or
        -not $resolvedTarget.StartsWith($resolvedRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw "Unsafe build cleanup target: $resolvedTarget"
    }
    return $resolvedTarget
}

function Reset-BuildDirectory {
    param([string] $AllowedRoot, [string] $Target)
    $safeTarget = Assert-SafeChildPath -Root $AllowedRoot -Target $Target
    if (Test-Path -LiteralPath $safeTarget) { Remove-Item -LiteralPath $safeTarget -Recurse -Force }
    [IO.Directory]::CreateDirectory($safeTarget) | Out-Null
    return $safeTarget
}

function Invoke-InDirectory {
    param([string] $Directory, [scriptblock] $Operation)
    Push-Location -LiteralPath $Directory
    try { & $Operation } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw "Command failed in $Directory with exit code $LASTEXITCODE" }
}

function Get-Sha256Hex {
    param([string] $Path)
    $stream = [IO.File]::OpenRead($Path)
    $algorithm = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($algorithm.ComputeHash($stream))).Replace('-', '') }
    finally { $algorithm.Dispose(); $stream.Dispose() }
}

function Get-AuthenticodeInfo {
    param([string] $Path)
    $signature = Get-AuthenticodeSignature -LiteralPath $Path
    return [ordered]@{
        valid = $signature.Status.ToString() -eq 'Valid'
        status = $signature.Status.ToString()
        subject = if ($signature.SignerCertificate) { $signature.SignerCertificate.Subject } else { $null }
        thumbprint = if ($signature.SignerCertificate) { $signature.SignerCertificate.Thumbprint } else { $null }
        timestamped = ($null -ne $signature.TimeStamperCertificate)
    }
}

function Read-WindowsReleaseNotes {
    param([string] $File, [string] $Tag)
    if (-not (Test-Path -LiteralPath $File -PathType Leaf)) { throw 'The tagged release requires RELEASE_NOTES.md.' }
    $lines = [IO.File]::ReadAllText($File).Trim() -split '\r?\n', 2
    if ($lines.Count -ne 2 -or $lines[0] -cne "# $Tag") { throw "Release notes must start with # $Tag followed by the English changes." }
    $notes = $lines[1].Trim()
    if (!$notes -or $notes.Length -gt 4000) { throw 'Release notes must contain 1 to 4000 characters.' }
    return $notes
}

function Assert-CleanGitTree {
    param([string] $Root)
    $status = @(& git -C $Root status --porcelain=v1 --untracked-files=all)
    if ($LASTEXITCODE -ne 0) { throw 'Unable to verify the Git working tree before release.' }
    if ($status.Count -gt 0) {
        $preview = ($status | Select-Object -First 20) -join [Environment]::NewLine
        throw "Release builds require a clean Git working tree. Commit or remove these inputs first:$([Environment]::NewLine)$preview"
    }
}

function New-WindowsPackageProject {
    param([string] $DesktopRoot, [string] $StagingRoot, [string] $ReleaseRoot, [switch] $PublicBeta)
    $appRoot = Join-Path $StagingRoot 'windows-app'
    [IO.Directory]::CreateDirectory($appRoot) | Out-Null
    Copy-Item -LiteralPath (Join-Path $DesktopRoot 'dist') -Destination $appRoot -Recurse
    $metadata = Get-Content -Raw -LiteralPath (Join-Path $DesktopRoot 'package.json') | ConvertFrom-Json
    $config = $metadata.build
    if ($PublicBeta) {
        $config.nsis.oneClick = $true
        $config.nsis.allowToChangeInstallationDirectory = $false
        $config.nsis.runAfterFinish = $true
        $guard = (Resolve-Path -LiteralPath (Join-Path $DesktopRoot 'scripts\public-beta-installer.nsh')).Path
        $config.nsis | Add-Member -NotePropertyName include -NotePropertyValue $guard
        $metadata.PSObject.Properties.Remove('dependencies')
    } else {
        & node (Join-Path $DesktopRoot 'scripts\stage-updater-runtime.mjs') $DesktopRoot $appRoot
        if ($LASTEXITCODE -ne 0) { throw 'The verified desktop updater could not be staged.' }
    }
    $config.directories.output = $ReleaseRoot
    $config | Add-Member -NotePropertyName electronVersion -NotePropertyValue $metadata.devDependencies.electron
    $config | Add-Member -NotePropertyName npmRebuild -NotePropertyValue $false
    foreach ($resource in $config.extraResources) { $resource.from = Join-Path $DesktopRoot $resource.from }
    $config.win.icon = Join-Path $DesktopRoot $config.win.icon
    $config.nsis.installerIcon = Join-Path $DesktopRoot $config.nsis.installerIcon
    $config.nsis.uninstallerIcon = Join-Path $DesktopRoot $config.nsis.uninstallerIcon
    foreach ($property in @('build', 'devDependencies', 'scripts')) { $metadata.PSObject.Properties.Remove($property) }
    $utf8 = [Text.UTF8Encoding]::new($false)
    [IO.File]::WriteAllText((Join-Path $appRoot 'package.json'), ($metadata | ConvertTo-Json -Depth 20), $utf8)
    [IO.File]::WriteAllText((Join-Path $appRoot 'electron-builder.json'), ($config | ConvertTo-Json -Depth 20), $utf8)
    return $appRoot
}

Assert-WindowsX64
$desktopRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$repoRoot = (Resolve-Path -LiteralPath (Join-Path $desktopRoot '..')).Path
$frontendRoot = Join-Path $repoRoot 'frontend-v2'
$packagingRoot = Join-Path $repoRoot 'packaging'
$allowedBuildRoot = Join-Path $desktopRoot 'build'
Assert-CleanGitTree -Root $repoRoot
$version = (Get-Content -Raw -LiteralPath (Join-Path $desktopRoot 'package.json') | ConvertFrom-Json).version
if ($version -notmatch '^\d+\.\d+\.\d+$') { throw 'A numeric desktop release version is required.' }
$releaseTag = "v$version"
$gitCommit = (& git -C $repoRoot rev-parse HEAD).Trim()
$channel = if ($PublicBeta) { 'beta' } elseif ($Qualification) { 'qualification' } else { 'stable' }
$releaseNotes = $null

if ($PublicBeta -and ($DiagnosticUnsigned -or $Qualification -or $PublisherSubject)) {
    throw 'Public betas use manual GitHub updates and cannot use diagnostic or signing options.'
}
if ($DiagnosticUnsigned -or $PublicBeta) { $env:CSC_IDENTITY_AUTO_DISCOVERY = 'false' }
if ($DiagnosticUnsigned) {
    if ($Qualification -or $PublisherSubject) { throw 'Unsigned diagnostics cannot use an update channel or publisher.' }
    Write-Warning 'Building a NON-DISTRIBUTABLE diagnostic package.'
} else {
    if ($SkipTests -or $PreparedEngineDirectory) { throw 'Release candidates require a full test run and a fresh engine build.' }
    $trackedApproval = @(& git -C $repoRoot ls-files -- docs/distribution/public-distribution-approval.json)
    if ($LASTEXITCODE -ne 0 -or $trackedApproval.Count -ne 0) { throw 'The private distribution approval must stay outside tracked Git files.' }
    if (-not $PublicBeta -and ($PublisherSubject -notmatch '^CN=' -or $PublisherSubject.Length -gt 256)) { throw 'Supply the approved Authenticode certificate subject (full distinguished name).' }
    $tagCommit = & git -C $repoRoot rev-parse --verify "refs/tags/$releaseTag^{commit}"
    if ($LASTEXITCODE -ne 0 -or $tagCommit -ne $gitCommit) { throw "The local tag $releaseTag must refer to the current commit." }
    & git -C $repoRoot ls-files --error-unmatch -- RELEASE_NOTES.md | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'RELEASE_NOTES.md must be tracked in the tagged commit.' }
    $releaseNotes = Read-WindowsReleaseNotes -File (Join-Path $repoRoot 'RELEASE_NOTES.md') -Tag $releaseTag
}
$runtimeConfig = [ordered]@{ version = 3; diagnosticUnsigned = [bool]$DiagnosticUnsigned; updates = @{ enabled = (-not $DiagnosticUnsigned); channel = $channel } }

# Validate documentation before any destructive staging/output cleanup.
if (-not $PythonExecutable) { $PythonExecutable = Join-Path $packagingRoot 'windows\.venv-build\Scripts\python.exe' }
if (-not (Test-Path -LiteralPath $PythonExecutable)) { throw 'Supply the existing Python 3.12.14 build interpreter for distribution preparation.' }
$PythonExecutable = (Resolve-Path -LiteralPath $PythonExecutable).Path
$pythonVersion = & $PythonExecutable -c 'import platform, struct; print(platform.python_version(), struct.calcsize(''P''))'
if ($LASTEXITCODE -ne 0 -or $pythonVersion -ne '3.12.14 8') { throw 'Use an isolated Python 3.12.14 x64 build environment.' }
$env:OPTIONMESH_SMOKE_PYTHON = $PythonExecutable
$distributionScript = Join-Path $PSScriptRoot 'prepare-distribution.py'
$approvalArguments = @()
if (-not $DiagnosticUnsigned) { $approvalArguments = @('--require-approved') }
& $PythonExecutable $distributionScript @approvalArguments
if ($LASTEXITCODE -ne 0) { throw 'Distribution documents are missing, stale or awaiting approval. No output cleaned.' }
[IO.Directory]::CreateDirectory($allowedBuildRoot) | Out-Null
$stagingRoot = Reset-BuildDirectory -AllowedRoot $allowedBuildRoot -Target (Join-Path $allowedBuildRoot 'staging')
& $PythonExecutable $distributionScript --destination (Join-Path $stagingRoot 'distribution') @approvalArguments
if ($LASTEXITCODE -ne 0) { throw 'Distribution document preparation failed.' }
$outputDirectory = (Get-Content -Raw -LiteralPath (Join-Path $desktopRoot 'package.json') | ConvertFrom-Json).build.directories.output
$releaseRoot = Join-Path $desktopRoot $outputDirectory
if ($outputDirectory -ne 'release') {
    $releaseRoot = Assert-SafeChildPath -Root (Join-Path $desktopRoot 'artifacts\releases') -Target $releaseRoot
}
if (Test-Path -LiteralPath (Join-Path $releaseRoot 'release-manifest.json')) { throw 'A completed release already occupies this destination. Preserve it and use a new version.' }
if (Test-Path -LiteralPath $releaseRoot) {
    $safeRelease = Assert-SafeChildPath -Root $desktopRoot -Target $releaseRoot
    Remove-Item -LiteralPath $safeRelease -Recurse -Force
}
[IO.Directory]::CreateDirectory($releaseRoot) | Out-Null
$runtimeConfigJson = $runtimeConfig | ConvertTo-Json -Depth 4
[IO.File]::WriteAllText((Join-Path $allowedBuildRoot 'desktop-config.json'), $runtimeConfigJson, [Text.UTF8Encoding]::new($false))
$updateStage = Join-Path $stagingRoot 'updates'
[IO.Directory]::CreateDirectory($updateStage) | Out-Null
if (-not ($DiagnosticUnsigned -or $PublicBeta)) {
    $feed = [ordered]@{
        provider = 'github'
        owner = '0xinmarket'
        repo = if ($Qualification) { 'OptionMesh-Release-Qualification' } else { 'OptionMesh' }
        publisherName = @($PublisherSubject)
        updaterCacheDirName = if ($Qualification) { 'optionmesh-terminal-qualification-updater' } else { 'optionmesh-terminal-updater' }
    }
    if ($Qualification) { $feed['private'] = $true }
    [IO.File]::WriteAllText((Join-Path $updateStage 'desktop-updates.json'), ($feed | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
}
& (Join-Path $PSScriptRoot 'prepare-cache-seed.ps1') -DestinationRoot (Join-Path $stagingRoot 'cache-seed') -SourceCacheRoot '' -PythonExecutable $PythonExecutable

if (-not $SkipDependencyInstall) {
    Invoke-InDirectory $frontendRoot { npm.cmd ci }
    Invoke-InDirectory $desktopRoot { npm.cmd ci }
}

if (-not $SkipTests) {
    Invoke-InDirectory $frontendRoot { npm.cmd run training:revision:build -- --output-only }
    Invoke-InDirectory $frontendRoot { npm.cmd run validate }
} else {
    Invoke-InDirectory $frontendRoot { npm.cmd run build }
    Invoke-InDirectory $frontendRoot { npm.cmd run smoke }
}

$engineStage = Join-Path $stagingRoot 'engine'
$preparedEngineManifestSha256 = $null
if ($PreparedEngineDirectory) {
    $prepared = (Resolve-Path -LiteralPath $PreparedEngineDirectory).Path
    if (-not (Test-Path -LiteralPath (Join-Path $prepared 'optionmesh-engine.exe'))) {
        throw 'Prepared engine directory does not contain optionmesh-engine.exe.'
    }
    $preparedEngineManifest = Join-Path $prepared 'engine-manifest.json'
    if (Test-Path -LiteralPath $preparedEngineManifest) {
        $preparedEngineManifestSha256 = Get-Sha256Hex -Path $preparedEngineManifest
    }
    Copy-Item -LiteralPath $prepared -Destination $engineStage -Recurse
} else {
    Invoke-InDirectory $repoRoot { & $PythonExecutable -m PyInstaller --noconfirm --clean --distpath (Join-Path $stagingRoot 'py-dist') --workpath (Join-Path $stagingRoot 'py-build') packaging\python\optionmesh-engine.spec }
    $builtEngine = Join-Path $stagingRoot 'py-dist\optionmesh-engine'
    if (-not (Test-Path -LiteralPath (Join-Path $builtEngine 'optionmesh-engine.exe'))) { throw 'PyInstaller onedir output is missing.' }
    Move-Item -LiteralPath $builtEngine -Destination $engineStage
}

# A prepared engine may predate the targeted PyInstaller data filter. These
# upstream PyArrow development assets are not required by the runtime.
foreach ($relativeDevelopmentPath in @('_internal\pyarrow\include', '_internal\pyarrow\tests')) {
    $developmentPath = Join-Path $engineStage $relativeDevelopmentPath
    if (Test-Path -LiteralPath $developmentPath) {
        $safeDevelopmentPath = Assert-SafeChildPath -Root $engineStage -Target $developmentPath
        Remove-Item -LiteralPath $safeDevelopmentPath -Recurse -Force
    }
}

$frontendStage = Join-Path $stagingRoot 'frontend'
Copy-Item -LiteralPath (Join-Path $frontendRoot 'dist') -Destination $frontendStage -Recurse
Invoke-InDirectory $desktopRoot { node scripts\smoke-engine.mjs (Join-Path $engineStage 'optionmesh-engine.exe') }
Invoke-InDirectory $desktopRoot { npm.cmd run icons }
Invoke-InDirectory $desktopRoot { npm.cmd run validate }
# Build steps may synchronize generated assets. Re-check the complete source tree
# immediately before packaging so the manifest always describes immutable inputs.
Assert-CleanGitTree -Root $repoRoot
$appRoot = New-WindowsPackageProject -DesktopRoot $desktopRoot -StagingRoot $stagingRoot -ReleaseRoot $releaseRoot -PublicBeta:$PublicBeta
$builder = Join-Path $desktopRoot 'node_modules\electron-builder\cli.js'
Invoke-InDirectory $appRoot { node $builder --win nsis --x64 --publish never --config electron-builder.json }
$asar = Join-Path $desktopRoot 'node_modules\@electron\asar\bin\asar.js'
$archive = @(& node $asar list (Join-Path $releaseRoot 'win-unpacked\resources\app.asar'))
if ($LASTEXITCODE -ne 0 -or -not ($archive -match 'dist[\\/]main[\\/]main\.js$') -or
    ($archive -match '[\\/]node_modules[\\/]lazy-val(?:[\\/]|$)')) {
    throw 'The installer must contain the compiled desktop app without the third-party lazy-val package.'
}
if ($PublicBeta -and ($archive -match '[\\/]node_modules(?:[\\/]|$)')) {
    throw 'Public beta must contain the compiled desktop app without runtime Node dependencies.'
}
if (-not $PublicBeta -and -not ($archive -match '[\\/]electron-updater[\\/]out[\\/]updater-lazy-value\.cjs$')) {
    throw 'The installer is missing the reviewed updater runtime.'
}

$unpackedExecutable = Join-Path $releaseRoot 'win-unpacked\OptionMesh Terminal.exe'
$packagedCli = Join-Path $releaseRoot 'win-unpacked\resources\engine\optionmesh.exe'
Invoke-InDirectory $desktopRoot { node scripts\smoke-engine.mjs (Join-Path $releaseRoot 'win-unpacked\resources\engine\optionmesh-engine.exe') --cli }
if (-not (Test-Path -LiteralPath $unpackedExecutable)) { throw 'Packaged Windows executable is missing.' }
& $PythonExecutable $distributionScript --verify (Join-Path $releaseRoot 'win-unpacked\resources\distribution') @approvalArguments
if ($LASTEXITCODE -ne 0) { throw 'Packaged distribution documents failed verification.' }
Invoke-InDirectory $desktopRoot { node scripts\smoke-packaged.mjs $unpackedExecutable }

$installer = Get-Item -LiteralPath (Join-Path $releaseRoot 'OptionMesh-Windows-x64.exe')
$authenticode = Get-AuthenticodeInfo -Path $installer.FullName
$signed = [bool]$authenticode.valid
if ($DiagnosticUnsigned) {
    if ($signed) { throw 'Diagnostic unexpectedly contains a signed installer.' }
    $renamed = Join-Path $releaseRoot "OptionMesh-Terminal-$version-Windows-x64-DIAGNOSTIC-UNSIGNED.exe"
    Move-Item -LiteralPath $installer.FullName -Destination $renamed
    $installer = Get-Item -LiteralPath $renamed
} elseif ($PublicBeta) {
    foreach ($executable in @($installer.FullName, $unpackedExecutable, $packagedCli, (Join-Path $releaseRoot 'win-unpacked\resources\engine\optionmesh-engine.exe'))) {
        if ((Get-AuthenticodeInfo -Path $executable).status -ne 'NotSigned') {
            throw 'The unsigned public beta contains an unexpected code-signing certificate.'
        }
    }
} elseif (-not $signed -or -not $authenticode.timestamped -or $authenticode.subject -cne $PublisherSubject) {
    $rejected = $installer.FullName.Substring(0, $installer.FullName.Length - 4) + '-NON-DISTRIBUTABLE-UNSIGNED.exe'
    Move-Item -LiteralPath $installer.FullName -Destination $rejected
    throw "Signed release rejected: check Authenticode trust, timestamp and publisher. Rejected artifact: $rejected"
} else {
    foreach ($executable in @($unpackedExecutable, $packagedCli, (Join-Path $releaseRoot 'win-unpacked\resources\engine\optionmesh-engine.exe'))) {
        $signedComponent = Get-AuthenticodeInfo -Path $executable
        if (-not $signedComponent.valid -or -not $signedComponent.timestamped -or $signedComponent.subject -cne $PublisherSubject) {
            throw "Signed release rejected: required executable does not have the approved timestamped signature: $executable"
        }
    }
    $sha512 = [Security.Cryptography.SHA512]::Create()
    $stream = [IO.File]::OpenRead($installer.FullName)
    try { $hashBytes = $sha512.ComputeHash($stream) }
    finally { $stream.Dispose(); $sha512.Dispose() }
    $file = [ordered]@{ url = $installer.Name; sha512 = [Convert]::ToBase64String($hashBytes); size = $installer.Length }
    $metadata = [ordered]@{ version = $version; files = @($file); path = $file.url; sha512 = $file.sha512; releaseDate = [DateTime]::UtcNow.ToString('o'); releaseNotes = $releaseNotes }
    # JSON is a valid YAML representation accepted by the pinned updater.
    [IO.File]::WriteAllText((Join-Path $releaseRoot 'latest.yml'), ($metadata | ConvertTo-Json -Depth 4), [Text.UTF8Encoding]::new($false))
}

$gitTree = (& git -C $repoRoot rev-parse 'HEAD^{tree}').Trim()
$cacheSeedManifestPath = Join-Path $stagingRoot 'cache-seed\cache-seed-manifest.json'
$cacheSeedManifest = Get-Content -Raw -LiteralPath $cacheSeedManifestPath | ConvertFrom-Json
$manifest = [ordered]@{
    version = $version
    tag = if ($DiagnosticUnsigned) { $null } else { $releaseTag }
    channel = if ($DiagnosticUnsigned) { 'diagnostic' } else { $channel }
    commit = $gitCommit
    sourceTree = $gitTree
    workingTreeClean = $true
    platform = 'windows-x64'
    diagnosticUnsigned = [bool]$DiagnosticUnsigned
    updatesEnabled = (-not $DiagnosticUnsigned)
    signed = [bool]$signed
    signing = [ordered]@{
        status = $authenticode.status
        subject = $authenticode.subject
        thumbprint = $authenticode.thumbprint
        timestamped = $authenticode.timestamped
    }
    installer = $installer.Name
    bytes = $installer.Length
    sha256 = Get-Sha256Hex -Path $installer.FullName
    cacheSeed = [ordered]@{
        fileCount = [int] $cacheSeedManifest.fileCount
        bytes = [long] $cacheSeedManifest.totalBytes
        manifestSha256 = Get-Sha256Hex -Path $cacheSeedManifestPath
    }
    engine = [ordered]@{
        executableSha256 = Get-Sha256Hex -Path (Join-Path $releaseRoot 'win-unpacked\resources\engine\optionmesh-engine.exe')
        preparedManifestSha256 = $preparedEngineManifestSha256
    }
    distribution = [ordered]@{
        fileCount = (Get-Content -Raw -LiteralPath (Join-Path $stagingRoot 'distribution\distribution-manifest.json') | ConvertFrom-Json).fileCount
        manifestSha256 = Get-Sha256Hex -Path (Join-Path $stagingRoot 'distribution\distribution-manifest.json')
    }
    inputs = [ordered]@{
        frontendPackageLockSha256 = Get-Sha256Hex -Path (Join-Path $frontendRoot 'package-lock.json')
        desktopPackageLockSha256 = Get-Sha256Hex -Path (Join-Path $desktopRoot 'package-lock.json')
        runtimeRequirementsSha256 = Get-Sha256Hex -Path (Join-Path $repoRoot 'requirements-runtime.txt')
        buildRequirementsSha256 = Get-Sha256Hex -Path (Join-Path $repoRoot 'requirements-build.txt')
        windowsRequirementsLockSha256 = Get-Sha256Hex -Path (Join-Path $repoRoot 'requirements-windows.lock')
    }
    builtAtUtc = [DateTime]::UtcNow.ToString('o')
}
$manifestPath = Join-Path $releaseRoot 'release-manifest.json'
$manifestJson = $manifest | ConvertTo-Json -Depth 4
[IO.File]::WriteAllText($manifestPath, $manifestJson, [Text.UTF8Encoding]::new($false))
$checksumPath = "$($installer.FullName).sha256"
$checksumLine = "$($manifest.sha256) *$($installer.Name)`n"
[IO.File]::WriteAllText($checksumPath, $checksumLine, [Text.UTF8Encoding]::new($false))
if ($PublicBeta) {
    Invoke-InDirectory $desktopRoot { node scripts\stage-windows-candidate.mjs $releaseRoot $gitCommit beta }
}
if ($TestInstaller) {
    & (Join-Path $PSScriptRoot 'smoke-installer.ps1') -Installer $installer.FullName
    if ($LASTEXITCODE -ne 0) { throw "Installer smoke failed with exit code $LASTEXITCODE" }
}
Write-Host "Installer: $($installer.FullName)"
Write-Host "SHA256: $($manifest.sha256)"
Write-Host "Checksum file: $checksumPath"
if (-not $signed) { Write-Warning 'Installer is unsigned; Windows SmartScreen may warn. This is not a signed production release.' }
if ($DiagnosticUnsigned) { Write-Warning 'Diagnostic package complete. NON DISTRIBUTABLE.' }
