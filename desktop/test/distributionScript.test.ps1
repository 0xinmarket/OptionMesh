$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if ($PSVersionTable.PSVersion.Major -ne 5) { throw 'Run this packaging check in Windows PowerShell 5.' }
$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$python = if ($env:OPTIONMESH_SMOKE_PYTHON) { $env:OPTIONMESH_SMOKE_PYTHON } else { Join-Path $repoRoot 'packaging\windows\.venv-build\Scripts\python.exe' }
$version = & $python -c 'import platform; print(platform.python_version())'
if ($LASTEXITCODE -ne 0 -or $version.Trim() -ne '3.12.14') { throw 'Expected existing Python 3.12.14 build environment.' }
Push-Location -LiteralPath $repoRoot
try {
    & $python -m unittest discover -s desktop/test -p test_distribution_preparation.py
    if ($LASTEXITCODE -ne 0) { throw 'Isolated distribution preparation tests failed.' }
    & $python desktop/scripts/prepare-distribution.py
    if ($LASTEXITCODE -ne 0) { throw 'Actual distribution inputs failed validation.' }
    $parseErrors = $null
    $tokens = $null
    $buildAst = [Management.Automation.Language.Parser]::ParseFile(
        (Join-Path $repoRoot 'desktop\scripts\build-windows-x64.ps1'),
        [ref] $tokens, [ref] $parseErrors)
    if ($parseErrors.Count) { throw ($parseErrors | Out-String) }
    $notesReader = $buildAst.Find({
        param($ast)
        $ast -is [Management.Automation.Language.FunctionDefinitionAst] -and $ast.Name -eq 'Read-WindowsReleaseNotes'
    }, $true)
    if (!$notesReader) { throw 'Release notes reader is missing.' }
    . ([scriptblock]::Create($notesReader.Extent.Text))
    $testNotes = [IO.Path]::GetTempFileName()
    try {
        [IO.File]::WriteAllLines($testNotes, @('# v0.1.4', '', 'A release note.'))
        if ((Read-WindowsReleaseNotes -File $testNotes -Tag 'v0.1.4') -ne 'A release note.') { throw 'Release note text did not round-trip.' }
        foreach ($invalid in @(@{ tag='v0.1.3'; body='A release note.' }, @{ tag='v0.1.4'; body='' }, @{ tag='v0.1.4'; body=('a' * 4001) })) {
            [IO.File]::WriteAllLines($testNotes, @('# v0.1.4', '', $invalid.body))
            $rejected = $false
            try { $null = Read-WindowsReleaseNotes -File $testNotes -Tag $invalid.tag } catch { $rejected = $true }
            if (!$rejected) { throw 'Unbound or invalid release notes were accepted.' }
        }
    } finally { Remove-Item -LiteralPath $testNotes -ErrorAction SilentlyContinue }
    $betaBuilder = $buildAst.Find({
        param($ast)
        $ast -is [Management.Automation.Language.FunctionDefinitionAst] -and $ast.Name -eq 'New-WindowsPackageProject'
    }, $true)
    if (!$betaBuilder) { throw 'Public beta staging function is missing.' }
    . ([scriptblock]::Create($betaBuilder.Extent.Text))
    $tempRoot = (Resolve-Path -LiteralPath ([IO.Path]::GetTempPath())).Path.TrimEnd('\')
    $fixture = Join-Path $tempRoot ('optionmesh-beta-config-' + [Guid]::NewGuid().ToString('N'))
    $fixtureDesktop = Join-Path $fixture 'desktop'
    try {
        [IO.Directory]::CreateDirectory((Join-Path $fixtureDesktop 'dist')) | Out-Null
        $fixtureScripts = [IO.Directory]::CreateDirectory((Join-Path $fixtureDesktop 'scripts')).FullName
        Copy-Item -LiteralPath (Join-Path $repoRoot 'desktop/scripts/public-beta-installer.nsh') -Destination $fixtureScripts
        Copy-Item -LiteralPath (Join-Path $repoRoot 'desktop/package.json') -Destination $fixtureDesktop
        $expected = (Get-Content -Raw -LiteralPath (Join-Path $fixtureDesktop 'package.json') | ConvertFrom-Json).build
        $betaRoot = New-WindowsPackageProject -DesktopRoot $fixtureDesktop -StagingRoot $fixture -ReleaseRoot (Join-Path $fixture 'release') -PublicBeta
        $config = Get-Content -Raw -LiteralPath (Join-Path $betaRoot 'electron-builder.json') | ConvertFrom-Json
        if (!$config.nsis.oneClick -or !$config.nsis.runAfterFinish -or $config.nsis.allowToChangeInstallationDirectory) {
            throw 'The beta must install and launch without an install-location page.'
        }
        if ($config.nsis.perMachine -or $config.nsis.deleteAppDataOnUninstall) {
            throw 'The beta must remain per-user and retain application data.'
        }
        if ($config.nsis.include -cne (Join-Path $fixtureScripts 'public-beta-installer.nsh')) {
            throw 'The beta must use the installer guard that waits for a manual close.'
        }
        if ($config.appId -ne $expected.appId -or $config.win.artifactName -ne $expected.win.artifactName) {
            throw 'The beta must keep the install identity and exact release asset name.'
        }
    } finally {
        if (Test-Path -LiteralPath $fixture) {
            $resolved = (Resolve-Path -LiteralPath $fixture).Path
            if ((Split-Path -Parent $resolved) -cne $tempRoot -or !(Split-Path -Leaf $resolved).StartsWith('optionmesh-beta-config-')) {
                throw 'Refusing to remove a directory outside the temporary beta fixture.'
            }
            Remove-Item -LiteralPath $resolved -Recurse -Force
        }
    }
    Write-Output 'PASS: PowerShell 5 / Python 3.12.14; distribution inputs, release notes and per-user beta installer staging.'
} finally { Pop-Location }
