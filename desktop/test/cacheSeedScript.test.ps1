$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Assert-True {
    param([bool] $Condition, [string] $Message)
    if (-not $Condition) { throw $Message }
}

function Write-TestFile {
    param([string] $Root, [string] $RelativePath, [int] $Bytes, [DateTime] $LastWriteUtc)
    $target = Join-Path $Root $RelativePath
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target)) | Out-Null
    $content = New-Object byte[] $Bytes
    for ($i = 0; $i -lt $Bytes; $i++) { $content[$i] = [byte] (65 + ($i % 26)) }
    [IO.File]::WriteAllBytes($target, $content)
    [IO.File]::SetLastWriteTimeUtc($target, $LastWriteUtc)
}

function Get-Sha256Hex {
    param([string] $Path)
    $stream = [IO.File]::OpenRead($Path)
    $algorithm = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($algorithm.ComputeHash($stream))).Replace('-', '').ToLowerInvariant() }
    finally { $algorithm.Dispose(); $stream.Dispose() }
}

function Get-Sha256Bytes {
    param([byte[]] $Bytes)
    $algorithm = [Security.Cryptography.SHA256]::Create()
    try { return $algorithm.ComputeHash($Bytes) }
    finally { $algorithm.Dispose() }
}

function Read-Manifest {
    param([string] $Destination)
    return Get-Content -LiteralPath (Join-Path $Destination 'cache-seed-manifest.json') -Raw | ConvertFrom-Json
}

function Get-TreeBytes {
    param([string] $Root)
    [long] $bytes = 0
    Get-ChildItem -LiteralPath $Root -Recurse -File | ForEach-Object { $bytes += [long] $_.Length }
    return $bytes
}

$desktopRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$pythonExecutable = if ($env:OPTIONMESH_SMOKE_PYTHON) { $env:OPTIONMESH_SMOKE_PYTHON } else { Join-Path $desktopRoot '..\packaging\windows\.venv-build\Scripts\python.exe' }
$buildRoot = Join-Path $desktopRoot 'build'
$testRoot = Join-Path $buildRoot 'cache-seed-script-test'
if (Test-Path -LiteralPath $testRoot) { Remove-Item -LiteralPath $testRoot -Recurse -Force }
[IO.Directory]::CreateDirectory($testRoot) | Out-Null

try {
    $source = Join-Path $testRoot 'source'
    $first = Join-Path $testRoot 'seed-a'
    $second = Join-Path $testRoot 'seed-b'
    $stamp = [DateTime]::SpecifyKind([DateTime]'2026-09-10T12:00:00Z', [DateTimeKind]::Utc)

    Write-TestFile -Root $source -RelativePath 'latest\aggregated\eth-chain.parquet' -Bytes 5000 -LastWriteUtc $stamp
    Write-TestFile -Root $source -RelativePath 'latest\aggregated\eth-chain.metadata.json' -Bytes 2000 -LastWriteUtc $stamp
    Write-TestFile -Root $source -RelativePath 'latest\derived\market-option-chain.parquet' -Bytes 5000 -LastWriteUtc $stamp
    Write-TestFile -Root $source -RelativePath 'latest\derived\all\vpin_radar_btc_binance_spot\latest.parquet' -Bytes 5000 -LastWriteUtc $stamp
    Write-TestFile -Root $source -RelativePath 'latest\derived\all\vpin_radar_cursor_btc_binance_spot\metadata.json' -Bytes 2000 -LastWriteUtc $stamp
    Write-TestFile -Root $source -RelativePath 'runtime\views\vpin-radar-btc.json' -Bytes 6000 -LastWriteUtc $stamp.AddMinutes(6)
    Write-TestFile -Root $source -RelativePath 'latest\normalized\spot-candles.parquet' -Bytes 5000 -LastWriteUtc $stamp
    Write-TestFile -Root $source -RelativePath 'latest\raw\binance\quotes.json' -Bytes 4000 -LastWriteUtc $stamp
    Write-TestFile -Root $source -RelativePath 'latest\normalized\aevo\option_chain\latest.parquet' -Bytes 2000 -LastWriteUtc $stamp
    Write-TestFile -Root $source -RelativePath 'latest\raw\AEVO\trades\latest.json' -Bytes 2000 -LastWriteUtc $stamp
    Write-TestFile -Root $source -RelativePath 'derived\all\option_metrics_btc_scope\date=2026-09-10\hour=12\snapshot.parquet' -Bytes 1000 -LastWriteUtc $stamp
    Write-TestFile -Root $source -RelativePath 'runtime\views\chain\recent.json' -Bytes 6000 -LastWriteUtc $stamp.AddMinutes(4)
    Write-TestFile -Root $source -RelativePath 'runtime\views\chain\older.json' -Bytes 6000 -LastWriteUtc $stamp.AddMinutes(1)
    Write-TestFile -Root $source -RelativePath 'runtime\views\flow\recent.json' -Bytes 6000 -LastWriteUtc $stamp.AddMinutes(3)
    Write-TestFile -Root $source -RelativePath 'runtime\views\volatility\recent.json' -Bytes 6000 -LastWriteUtc $stamp.AddMinutes(2)
    Write-TestFile -Root $source -RelativePath 'runtime\views\market-chain\giant.json' -Bytes 260000 -LastWriteUtc $stamp.AddMinutes(5)
    Write-TestFile -Root $source -RelativePath 'latest\aggregated\state.sqlite' -Bytes 64 -LastWriteUtc $stamp
    Write-TestFile -Root $source -RelativePath 'latest\raw\okx\debug.log' -Bytes 64 -LastWriteUtc $stamp
    Write-TestFile -Root $source -RelativePath 'latest\raw\okx\tool.exe' -Bytes 64 -LastWriteUtc $stamp
    Write-TestFile -Root $source -RelativePath 'runtime\views\overview\note.txt' -Bytes 64 -LastWriteUtc $stamp
    Write-TestFile -Root $source -RelativePath 'runtime\views\flow\scratch.tmp' -Bytes 64 -LastWriteUtc $stamp
    Write-TestFile -Root $source -RelativePath 'runtime\views\flow\cache-wal' -Bytes 64 -LastWriteUtc $stamp

    $script = Join-Path $desktopRoot 'scripts\prepare-cache-seed.ps1'
    & $script -SourceCacheRoot $source -DestinationRoot $first -MaxBytes 300000 -PythonExecutable $pythonExecutable | Out-Host
    & $script -SourceCacheRoot $source -DestinationRoot $second -MaxBytes 300000 -PythonExecutable $pythonExecutable | Out-Host

    $manifest = Read-Manifest -Destination $first
    $repeat = Read-Manifest -Destination $second
    $treeBytes = Get-TreeBytes -Root $first
    $paths = @($manifest.files | ForEach-Object { $_.path })
    $repeatFiles = @($repeat.files | ForEach-Object { "$($_.path)|$($_.bytes)|$($_.sha256)" })
    $firstFiles = @($manifest.files | ForEach-Object { "$($_.path)|$($_.bytes)|$($_.sha256)" })

    Assert-True ([long] $manifest.totalBytes -le [long] $manifest.selection.payloadBudgetBytes) 'payload exceeds reserved payload budget'
    Assert-True ($treeBytes -le 300000) 'seed tree exceeds MaxBytes'
    Assert-True (-not $manifest.selection.PSObject.Properties['candidates']) 'manifest still contains duplicated candidates table'
    Assert-True (-not $manifest.selection.PSObject.Properties['included']) 'manifest still contains duplicated included table'
    Assert-True (-not $manifest.selection.PSObject.Properties['omitted']) 'manifest still contains duplicated omitted table'
    Assert-True ([int] $manifest.fileCount -eq $paths.Count) 'fileCount does not match files'
    Assert-True (($firstFiles -join "`n") -eq ($repeatFiles -join "`n")) 'repeat run changed deterministic paths, sizes, or sha256'
    Assert-True ($paths -contains 'latest/aggregated/eth-chain.parquet') 'canonical aggregated snapshot missing'
    Assert-True ($paths -contains 'latest/derived/market-option-chain.parquet') 'canonical derived snapshot missing'
    Assert-True ($paths -contains 'latest/normalized/spot-candles.parquet') 'canonical normalized snapshot missing'
    Assert-True ($paths -contains 'latest/raw/binance/quotes.json') 'public raw snapshot missing'
    Assert-True ($paths -contains 'derived/all/option_metrics_btc_scope/date=2026-09-10/hour=12/snapshot.parquet') 'factual OI history missing'
    Assert-True ($paths -contains 'runtime/views/chain/recent.json') 'chain read model missing'
    Assert-True ($paths -contains 'runtime/views/flow/recent.json') 'flow read model missing'
    Assert-True (-not (($paths -join "`n") -match '(?i)(^|/)vpin[-_]')) 'removed VPIN payload was included in seed'
    Assert-True (-not (($paths -join "`n") -match '(?i)(^|/)aevo/')) 'removed AEVO venue was included in seed'
    Assert-True (Test-Path -LiteralPath (Join-Path $source 'latest\normalized\aevo\option_chain\latest.parquet')) 'seed selection changed the original source cache'
    Assert-True (-not ($paths -contains 'runtime/views/market-chain/giant.json')) 'oversized read-model family monopolized budget'
    Assert-True (-not ($paths -contains 'runtime/views/chain/older.json')) 'older same-family read model should be omitted under budget'
    Assert-True (-not (($paths -join "`n") -match '(?i)(sqlite|\.log|\.tmp|-wal|-shm|\.exe|\.txt)')) 'excluded file type was included'

    $families = @($manifest.selection.includedSummary | Where-Object { $_.tier -eq 'read-model' } | ForEach-Object { $_.family } | Sort-Object -Unique)
    Assert-True (($families -join ',') -eq 'chain,flow') 'read-model diversity selection changed'
    Assert-True ([int] $manifest.selection.omittedCount -ge 3) 'omitted candidates were not documented'
    Assert-True ([long] $manifest.selection.omittedBytes -gt 0) 'omitted bytes were not documented'

    foreach ($file in $manifest.files) {
        $payload = Join-Path (Join-Path $first 'payload') ($file.path -replace '/', '\')
        Assert-True (Test-Path -LiteralPath $payload -PathType Leaf) "payload file missing: $($file.path)"
        Assert-True (((Get-Item -LiteralPath $payload).Attributes -band [IO.FileAttributes]::ReparsePoint) -eq 0) "payload reparse point retained: $($file.path)"
        Assert-True ((Get-Item -LiteralPath $payload).Length -eq [long] $file.bytes) "payload size mismatch: $($file.path)"
        Assert-True ((Get-Sha256Hex -Path $payload) -eq $file.sha256) "payload sha256 mismatch: $($file.path)"
    }

    $commercialSource = Join-Path $testRoot 'commercial-source'
    $rawRoot = Join-Path $commercialSource 'latest\derived\all\market_option_chain_raw'
    $viewsRoot = Join-Path $commercialSource 'runtime\views'
    [IO.Directory]::CreateDirectory($rawRoot) | Out-Null
    [IO.Directory]::CreateDirectory($viewsRoot) | Out-Null
    $rawPath = Join-Path $rawRoot 'latest.parquet'
    $catalogPath = Join-Path $commercialSource 'latest\normalized\deribit\instrument_catalog\latest.parquet'
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($catalogPath)) | Out-Null
    & $pythonExecutable -c "import pandas as pd,sys; pd.DataFrame({'underlying':['BTC','ETH','SOL','XRP','DOGE'],'option_type':['C']*5}).to_parquet(sys.argv[1]); pd.DataFrame({'underlying':['BTC','ETH','SOL','XRP','DOGE'],'open_interest':[1.0]*5}).to_parquet(sys.argv[2])" $catalogPath $rawPath
    if ($LASTEXITCODE -ne 0) { throw 'Unable to create option catalog test fixture.' }
    $metadata = @{ latest_market_timestamp_ns = [long] ([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() * 1000000) } | ConvertTo-Json
    [IO.File]::WriteAllText((Join-Path $rawRoot 'metadata.json'), $metadata)
    $identity = 'market-chain|ALL|RAW|OI|oi-history-scope-v16-reference|5000|deribit'
    $digest = Get-Sha256Bytes ([Text.Encoding]::UTF8.GetBytes($identity))
    $viewKey = 'market-chain-' + (([BitConverter]::ToString($digest)).Replace('-', '').ToLowerInvariant()).Substring(0, 32)
    $aggregatedIdentity = $identity.Replace('|RAW|', '|AGGREGATED|')
    $aggregatedDigest = Get-Sha256Bytes ([Text.Encoding]::UTF8.GetBytes($aggregatedIdentity))
    $aggregatedKey = 'market-chain-' + (([BitConverter]::ToString($aggregatedDigest)).Replace('-', '').ToLowerInvariant()).Substring(0, 32)
    $oiView = @{
        read_model = @{ schema_version = 2; key = $viewKey }
        payload = @{
            scope = 'RAW · MULTI-TICKER'
            observed_at = [DateTimeOffset]::UtcNow.ToString('o')
            ticker_summaries = @('BTC', 'ETH', 'SOL', 'XRP', 'DOGE' | ForEach-Object { @{ underlying = $_ } })
            oi_source_coverage = @(1..8 | ForEach-Object { @{ oi_supported = $true; oi_available = 1; oi_fresh = 0 } })
        }
    }
    $viewPath = Join-Path $viewsRoot "$viewKey.json"
    [IO.File]::WriteAllText($viewPath, ($oiView | ConvertTo-Json -Depth 6))
    $aggregatedView = $oiView | ConvertTo-Json -Depth 6 | ConvertFrom-Json
    $aggregatedView.read_model.key = $aggregatedKey
    $aggregatedView.payload.scope = 'AGGREGATED · MULTI-TICKER'
    [IO.File]::WriteAllText((Join-Path $viewsRoot "$aggregatedKey.json"), ($aggregatedView | ConvertTo-Json -Depth 6))
    $taintedRoot = Join-Path $commercialSource 'latest\derived\all\old-exposure'
    $cleanRoot = Join-Path $commercialSource 'latest\derived\all\current-exposure'
    [IO.Directory]::CreateDirectory($taintedRoot) | Out-Null
    [IO.Directory]::CreateDirectory($cleanRoot) | Out-Null
    & $pythonExecutable -c "import pandas as pd,sys; pd.DataFrame({'venues':['bybit, AEVO'],'value':[42.0]}).to_parquet(sys.argv[1]); pd.DataFrame({'venues':['bybit'],'underlying':['AEVO'],'value':[42.0]}).to_parquet(sys.argv[2])" (Join-Path $taintedRoot 'latest.parquet') (Join-Path $cleanRoot 'latest.parquet')
    if ($LASTEXITCODE -ne 0) { throw 'Unable to create removed-venue fixture.' }
    [IO.File]::WriteAllText((Join-Path $taintedRoot 'metadata.json'), '{}')
    & $script -SourceCacheRoot $commercialSource -DestinationRoot (Join-Path $testRoot 'commercial-seed') -MaxBytes 300000 -RequireFreshOi -PythonExecutable $pythonExecutable | Out-Host
    $cleanManifest = Read-Manifest -Destination (Join-Path $testRoot 'commercial-seed')
    Assert-True (-not ($cleanManifest.files.path -match 'old-exposure/')) 'mixed AEVO derivative or metadata was bundled'
    Assert-True ($cleanManifest.files.path -contains 'latest/derived/all/current-exposure/latest.parquet') 'underlying AEVO was confused with a removed venue'
    Assert-True (Test-Path -LiteralPath (Join-Path $taintedRoot 'latest.parquet')) 'removed-venue check changed source facts'
    $oiView.read_model.key = 'market-chain-wrong-limit'
    [IO.File]::WriteAllText($viewPath, ($oiView | ConvertTo-Json -Depth 6))
    $rejected = $false
    try {
        & $script -SourceCacheRoot $commercialSource -DestinationRoot (Join-Path $testRoot 'wrong-view-seed') -MaxBytes 300000 -RequireFreshOi -PythonExecutable $pythonExecutable | Out-Null
    } catch { $rejected = $true }
    Assert-True $rejected 'commercial seed accepted an OI view for a different request'
    $oiView.read_model.key = $viewKey
    $oiView.payload.ticker_summaries = @('BTC', 'ETH', 'SOL', 'XRP' | ForEach-Object { @{ underlying = $_ } })
    [IO.File]::WriteAllText($viewPath, ($oiView | ConvertTo-Json -Depth 6))
    $rejected = $false
    try {
        & $script -SourceCacheRoot $commercialSource -DestinationRoot (Join-Path $testRoot 'incomplete-seed') -MaxBytes 300000 -RequireFreshOi -PythonExecutable $pythonExecutable | Out-Null
    } catch { $rejected = $true }
    Assert-True $rejected 'commercial seed accepted a missing discovered underlying'
    $oiView.payload.ticker_summaries = @('BTC', 'ETH', 'SOL', 'XRP', 'DOGE' | ForEach-Object { @{ underlying = $_ } })
    $oiView.payload.observed_at = [DateTimeOffset]::UtcNow.AddHours(-1).ToString('o')
    [IO.File]::WriteAllText($viewPath, ($oiView | ConvertTo-Json -Depth 6))
    $rejected = $false
    try {
        & $script -SourceCacheRoot $commercialSource -DestinationRoot (Join-Path $testRoot 'stale-view-seed') -MaxBytes 300000 -RequireFreshOi -PythonExecutable $pythonExecutable | Out-Null
    } catch { $rejected = $true }
    Assert-True $rejected 'commercial seed accepted a stale OI read model'
    $oiView.payload.observed_at = [DateTimeOffset]::UtcNow.ToString('o')
    [IO.File]::WriteAllText($viewPath, ($oiView | ConvertTo-Json -Depth 6))
    & $pythonExecutable -c "import pandas as pd,sys; pd.DataFrame({'underlying':['BTC','ETH','SOL','XRP'],'open_interest':[1.0]*4}).to_parquet(sys.argv[1])" $rawPath
    if ($LASTEXITCODE -ne 0) { throw 'Unable to create incomplete RAW OI test fixture.' }
    $rejected = $false
    try {
        & $script -SourceCacheRoot $commercialSource -DestinationRoot (Join-Path $testRoot 'incomplete-raw-seed') -MaxBytes 300000 -RequireFreshOi -PythonExecutable $pythonExecutable | Out-Null
    } catch { $rejected = $true }
    Assert-True $rejected 'commercial seed accepted a missing RAW OI underlying'

    # Load the existing copy boundary only; no live cache or source writer is used.
    $parseTokens = $null; $parseErrors = $null
    $ast = [Management.Automation.Language.Parser]::ParseFile($script, [ref] $parseTokens, [ref] $parseErrors)
    foreach ($function in $ast.EndBlock.Statements | Where-Object { $_ -is [Management.Automation.Language.FunctionDefinitionAst] -and $_.Name -in @('Assert-SafeChildPath','Convert-ToManifestPath','Get-Sha256Hex','Copy-SeedFile','Get-ManifestReserveBytes') }) {
        . ([scriptblock]::Create($function.Extent.Text))
    }
    $manyPaths = @(1..6000 | ForEach-Object { @{ relativePath = ('latest/normalized/' + ('x' * 110) + "/$_.parquet"); bytes = 100 } })
    $reserve = Get-ManifestReserveBytes -MaxBytes 150MB -Files $manyPaths
    Assert-True ($reserve -gt (Get-ManifestReserveBytes -MaxBytes 150MB)) 'many small files did not reserve manifest entry bytes'
    $entries = @($manyPaths | ForEach-Object { @{ path = $_.relativePath; bytes = 100; sha256 = ('f' * 64) } })
    $entryBytes = [Text.Encoding]::UTF8.GetByteCount((ConvertTo-Json -InputObject $entries -Depth 4))
    Assert-True ($reserve -ge $entryBytes) 'manifest allowance cannot hold the selected file list'
    $changingSource = Join-Path $testRoot 'changing-source'
    $changingTarget = Join-Path $testRoot 'changing-target'
    Write-TestFile -Root $changingSource -RelativePath 'latest\raw\growing.json' -Bytes 128 -LastWriteUtc $stamp
    [IO.Directory]::CreateDirectory($changingTarget) | Out-Null
    $copy = Copy-SeedFile -SourceRoot $changingSource -PayloadRoot $changingTarget -RelativePath 'latest\raw\growing.json' -MaxBytes 64
    Assert-True ($null -eq $copy) 'copy accepted bytes above the remaining budget'
    Assert-True (-not (Test-Path -LiteralPath (Join-Path $changingTarget 'latest\raw\growing.json'))) 'rejected oversized copy retained a payload'
    $copy = Copy-SeedFile -SourceRoot $changingSource -PayloadRoot $changingTarget -RelativePath 'latest\raw\growing.json' -MaxBytes 128
    Assert-True ([long] $copy.bytes -eq 128) 'copy rejected the exact remaining budget'
    function Copy-Item {
        param([string] $LiteralPath, [string] $Destination)
        Microsoft.PowerShell.Management\Copy-Item -LiteralPath $LiteralPath -Destination $Destination -Force
        [IO.File]::AppendAllText($Destination, 'x')
    }
    try {
        $copy = Copy-SeedFile -SourceRoot $changingSource -PayloadRoot $changingTarget -RelativePath 'latest\raw\growing.json' -MaxBytes 128
        Assert-True ($null -eq $copy) 'copy accepted growth while copying'
        Assert-True (-not (Test-Path -LiteralPath (Join-Path $changingTarget 'latest\raw\growing.json'))) 'copy retained bytes grown beyond budget'
    } finally { Remove-Item Function:Copy-Item }
} finally {
    if (Test-Path -LiteralPath $testRoot) { Remove-Item -LiteralPath $testRoot -Recurse -Force }
}
