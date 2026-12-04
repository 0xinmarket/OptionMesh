$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSHOME 'Modules\Microsoft.PowerShell.Utility')
$script = Join-Path $PSScriptRoot '..\scripts\smoke-installer.ps1'
$fakeInstaller = Join-Path $env:SystemRoot 'System32\cmd.exe'
$existing = Join-Path $env:TEMP ('OptionMesh-Smoke-Guard-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $existing | Out-Null

# All cases must stop before Start-Process. cmd.exe is never an installer here.
$cases = @(
    @{ args=@('-InstallDirectory', $PSScriptRoot); expected='must remain under the current TEMP' },
    @{ args=@('-InstallDirectory', $existing); expected='directory already exists' },
    @{ args=@('-UpgradeFrom', $fakeInstaller); expected='two different installer builds' },
    @{ args=@('-PreservedFiles', $fakeInstaller); expected='isolated under TEMP' },
    @{ args=@('-CheckIsolatedWindowsProfile'); expected='requires an upgrade installer' }
)
foreach ($case in $cases) {
    $ErrorActionPreference = 'Continue'
    try {
        $output = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $script -Installer $fakeInstaller @($case.args) 2>&1
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = 'Stop' }
    if ($code -ne 1 -or ($output -join "`n") -notlike ('*' + $case.expected + '*')) {
        throw ('Installer guard failed: ' + $case.expected + "`n" + ($output -join "`n"))
    }
}
# Exercise orchestration with stand-ins, without starting an installer or touching a Windows profile.
$tokens = $null
$parseErrors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($script, [ref]$tokens, [ref]$parseErrors)
if ($parseErrors) { throw 'Installer smoke script did not parse.' }
$lifecycle = @($ast.EndBlock.Statements | Where-Object { $_ -is [System.Management.Automation.Language.TryStatementAst] })
if ($lifecycle.Count -ne 1) { throw 'Expected a single installer lifecycle.' }
$steps = New-Object 'System.Collections.Generic.List[string]'
$installerPath = 'new.exe'
$UpgradeFrom = 'old.exe'
$installers = @($UpgradeFrom, $installerPath)
$RunApplicationSmoke = $true
function Install-TestBuild([string] $Build) { $steps.Add($Build) }
function Uninstall-TestBuild { $steps.Add('uninstall') }
$appExecutable = Join-Path $existing ('OptionMesh ' + [char]0xe9 + '.exe')
$probe = Join-Path $existing 'probe.cjs'
$capturedArguments = Join-Path $existing 'argv.json'
Set-Content -LiteralPath $probe -Encoding ASCII -Value 'require("node:fs").writeFileSync(require("node:path").join(__dirname, "argv.json"), JSON.stringify(process.argv.slice(2)))'
try {
    $probeLifecycle = $lifecycle[0].Extent.Text.Replace('(Join-Path $PSScriptRoot ''smoke-packaged.mjs'')', '$probe')
    & ([scriptblock]::Create($probeLifecycle))
    $received = Get-Content -LiteralPath $capturedArguments -Encoding UTF8 -Raw | ConvertFrom-Json
    if ($received.Count -ne 2 -or $received[0] -cne $appExecutable -or $received[1] -cne '--legacy-profile') {
        throw 'PowerShell must pass the legacy profile switch as one native argument.'
    }
} finally {
    foreach ($testFile in @($probe, $capturedArguments)) {
        if (Test-Path -LiteralPath $testFile) { Remove-Item -LiteralPath $testFile }
    }
}
if (($steps -join ',') -cne 'old.exe,new.exe,uninstall,new.exe,uninstall') {
    throw "Unexpected upgrade and reinstallation sequence: $($steps -join ',')"
}

$assertion = @($ast.EndBlock.Statements | Where-Object {
    $_ -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $_.Name -ceq 'Assert-PreservedFiles'
})
if ($assertion.Count -ne 1) { throw 'Expected a single profile integrity check.' }
. ([scriptblock]::Create($assertion[0].Extent.Text))
$fixture = Join-Path $existing 'preferences.json'
try {
    Set-Content -LiteralPath $fixture -Value 'test note saved'
    $preserved = @{}
    $preserved[$fixture] = (Get-FileHash -LiteralPath $fixture).Hash
    Assert-PreservedFiles
    Set-Content -LiteralPath $fixture -Value 'test note lost!'
    $rejected = $false
    try { Assert-PreservedFiles } catch { $rejected = $_.Exception.Message -like '*changed or deleted*' }
    if (-not $rejected) { throw 'The profile integrity check accepted modified data.' }
} finally {
    if (Test-Path -LiteralPath $fixture) { Remove-Item -LiteralPath $fixture }
    Remove-Item -LiteralPath $existing
}
Write-Output 'PASS: installer guards, upgrade and reinstallation sequence, and rejection of modified profile data.'
