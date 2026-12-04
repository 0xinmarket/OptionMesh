param(
    [string] $SourceCacheRoot = $env:OPTIONMESH_CACHE_SEED_SOURCE,
    [string] $DestinationRoot = '',
    [long] $MaxBytes = 150MB,
    [switch] $RequireFreshOi,
    [string] $PythonExecutable = ''
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Assert-SafeChildPath {
    param([string] $Root, [string] $Target)
    $resolvedRoot = [IO.Path]::GetFullPath($Root).TrimEnd('\')
    $resolvedTarget = [IO.Path]::GetFullPath($Target).TrimEnd('\')
    if ($resolvedTarget.Equals($resolvedRoot, [StringComparison]::OrdinalIgnoreCase) -or
        -not $resolvedTarget.StartsWith($resolvedRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw "Unsafe cache-seed target: $resolvedTarget"
    }
    return $resolvedTarget
}

function Reset-SeedDirectory {
    param([string] $AllowedRoot, [string] $Target)
    $safeTarget = Assert-SafeChildPath -Root $AllowedRoot -Target $Target
    if (Test-Path -LiteralPath $safeTarget) { Remove-Item -LiteralPath $safeTarget -Recurse -Force }
    [IO.Directory]::CreateDirectory($safeTarget) | Out-Null
    return $safeTarget
}

function Get-Sha256Hex {
    param([string] $Path)
    $stream = [IO.File]::OpenRead($Path)
    $algorithm = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($algorithm.ComputeHash($stream))).Replace('-', '').ToLowerInvariant() }
    finally { $algorithm.Dispose(); $stream.Dispose() }
}

function Get-RelativeChildPath {
    param([string] $Root, [string] $Child)
    $resolvedRoot = [IO.Path]::GetFullPath($Root).TrimEnd('\')
    $resolvedChild = [IO.Path]::GetFullPath($Child)
    if (-not $resolvedChild.StartsWith($resolvedRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw "Path is outside cache seed source: $resolvedChild"
    }
    return $resolvedChild.Substring($resolvedRoot.Length + 1)
}

function Convert-ToManifestPath {
    param([string] $RelativePath)
    return $RelativePath.Replace('\', '/')
}

function Test-SeedFileAllowed {
    param([IO.FileInfo] $File)
    if (($File.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { return $false }
    if ($File.Extension -notin @('.json', '.parquet')) { return $false }
    if ($File.Name -match '(?i)(\.lock$|\.tmp$|-wal$|-shm$)') { return $false }
    return $true
}

function Get-ReadModelFamily {
    param([string] $RelativePath, [string] $SourceRoot)
    $normalized = (Convert-ToManifestPath -RelativePath $RelativePath).ToLowerInvariant()
    $suffix = $normalized.Substring('runtime/views/'.Length)
    $first = ($suffix -split '/')[0]
    if (-not $first) { $first = [IO.Path]::GetFileNameWithoutExtension($suffix) }
    $family = $first -replace '_', '-'
    if ($family -match '^market-chain') {
        try {
            $view = Get-Content -Raw -LiteralPath (Join-Path $SourceRoot $RelativePath) | ConvertFrom-Json
            if ($view.payload.ticker_summaries -and $view.payload.scope -match '^(RAW|AGGREGATED)') {
                return "market-chain-$($matches[1].ToLowerInvariant())-oi"
            }
        } catch { }
        return 'market-chain'
    }
    if ($family -match '^chain') { return 'chain' }
    if ($family -match '^interval-flow') { return 'interval-flow' }
    if ($family -match '^(live-flow|flow-alerts|flow)') { return 'flow' }
    if ($family -match '^volatility') { return 'volatility' }
    if ($family -match '^overview') { return 'overview' }
    if ($family -match '^oi') { return 'oi' }
    return $family
}

function New-Candidate {
    param(
        [string] $SourceRoot,
        [IO.FileInfo] $File,
        [string] $Tier,
        [int] $Priority,
        [string] $Family
    )
    $relative = Get-RelativeChildPath -Root $SourceRoot -Child $File.FullName
    return [ordered]@{
        fullPath = $File.FullName
        path = Convert-ToManifestPath -RelativePath $relative
        relativePath = $relative
        bytes = [long] $File.Length
        tier = $Tier
        priority = $Priority
        family = $Family
        lastWriteUtc = $File.LastWriteTimeUtc.ToString('o')
    }
}

function Get-CacheSeedCandidates {
    param([string] $SourceRoot)
    $candidates = [System.Collections.Generic.List[object]]::new()
    $roots = @(
        @{ relative = 'latest\aggregated'; tier = 'canonical'; priority = 0; family = 'latest-aggregated' },
        @{ relative = 'latest\derived'; tier = 'canonical'; priority = 0; family = 'latest-derived' },
        @{ relative = 'latest\normalized'; tier = 'canonical'; priority = 0; family = 'latest-normalized' },
        @{ relative = 'latest\raw'; tier = 'public-raw'; priority = 1; family = 'latest-raw' },
        @{ relative = 'runtime\views'; tier = 'read-model'; priority = 2; family = 'runtime-view' }
    )
    foreach ($root in $roots) {
        $absoluteRoot = Join-Path $SourceRoot $root.relative
        if (-not (Test-Path -LiteralPath $absoluteRoot -PathType Container)) { continue }
        Get-ChildItem -LiteralPath $absoluteRoot -Recurse -File | Where-Object { Test-SeedFileAllowed -File $_ } | ForEach-Object {
            $relative = Get-RelativeChildPath -Root $SourceRoot -Child $_.FullName
            $manifestPath = Convert-ToManifestPath -RelativePath $relative
            if ($manifestPath -match '(?i)(^|/)vpin(?:[-_/]|$)') { return }
            if ($manifestPath -match '(?i)^latest/[^/]+/aevo/') { return }
            if ($script:removedVenuePaths -contains $manifestPath.Substring(0, $manifestPath.LastIndexOf('/'))) { return }
            $family = if ($root.tier -eq 'read-model') { Get-ReadModelFamily -RelativePath $relative -SourceRoot $SourceRoot } else { $root.family }
            $candidates.Add((New-Candidate -SourceRoot $SourceRoot -File $_ -Tier $root.tier -Priority $root.priority -Family $family))
        }
    }
    $historyRoot = Join-Path $SourceRoot 'derived\all'
    if (Test-Path -LiteralPath $historyRoot -PathType Container) {
        Get-ChildItem -LiteralPath $historyRoot -Directory | Where-Object {
            $_.Name -like 'option_metrics_*' -and ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) -eq 0
        } | ForEach-Object {
            Get-ChildItem -LiteralPath $_.FullName -Recurse -File -Filter '*.parquet' | Where-Object {
                (Test-SeedFileAllowed -File $_) -and $_.FullName -match '[\\/]date=\d{4}-\d{2}-\d{2}[\\/]hour=\d{2}[\\/]'
            } | ForEach-Object {
                $candidates.Add((New-Candidate -SourceRoot $SourceRoot -File $_ -Tier 'oi-history' -Priority 3 -Family 'option-metrics'))
            }
        }
    }
    return @($candidates.ToArray() | Sort-Object @{ Expression = { $_['priority'] }; Ascending = $true }, @{ Expression = { $_['family'] }; Ascending = $true }, @{ Expression = { $_['path'] }; Ascending = $true })
}

function Add-SelectedCandidate {
    param(
        [object] $Candidate,
        [long] $MaxBytes,
        [ref] $TotalBytes,
        [System.Collections.Generic.List[object]] $Selected,
        [System.Collections.Generic.List[object]] $Omitted
    )
    if ([long] $Candidate.bytes -gt ($MaxBytes - [long] $TotalBytes.Value)) {
        $Omitted.Add([ordered]@{
            path = $Candidate.path
            bytes = [long] $Candidate.bytes
            tier = $Candidate.tier
            family = $Candidate.family
            reason = 'budget_exceeded'
        })
        return
    }
    $Selected.Add($Candidate)
    $TotalBytes.Value = [long] $TotalBytes.Value + [long] $Candidate.bytes
}

function Select-CacheSeedCandidates {
    param([object[]] $Candidates, [long] $PayloadBudgetBytes)
    $selected = [System.Collections.Generic.List[object]]::new()
    $omitted = [System.Collections.Generic.List[object]]::new()
    [long] $totalBytes = 0

    $front = @($Candidates | Where-Object { $_.tier -notin @('read-model', 'oi-history') } | Sort-Object @{ Expression = { $_['priority'] }; Ascending = $true }, @{ Expression = { $_['path'] }; Ascending = $true })
    foreach ($candidate in $front) {
        Add-SelectedCandidate -Candidate $candidate -MaxBytes $PayloadBudgetBytes -TotalBytes ([ref] $totalBytes) -Selected $selected -Omitted $omitted
    }

    $views = @($Candidates | Where-Object { $_.tier -eq 'read-model' })
    $families = @{}
    foreach ($candidate in $views) {
        if (-not $families.ContainsKey($candidate.family)) { $families[$candidate.family] = [System.Collections.Generic.List[object]]::new() }
        $families[$candidate.family].Add($candidate)
    }
    foreach ($family in @($families.Keys)) {
        $ordered = @($families[$family].ToArray() | Sort-Object @{ Expression = { $_['lastWriteUtc'] }; Descending = $true }, @{ Expression = { $_['path'] }; Ascending = $true })
        $families[$family].Clear()
        foreach ($candidate in $ordered) { $families[$family].Add($candidate) }
    }

    foreach ($family in @($families.Keys | Sort-Object)) {
        $items = $families[$family]
        if ($items.Count -le 0) { continue }
        Add-SelectedCandidate -Candidate $items[0] -MaxBytes $PayloadBudgetBytes -TotalBytes ([ref] $totalBytes) -Selected $selected -Omitted $omitted
        for ($index = 1; $index -lt $items.Count; $index++) {
            $candidate = $items[$index]
            $omitted.Add([ordered]@{
                path = $candidate.path
                bytes = [long] $candidate.bytes
                tier = $candidate.tier
                family = $candidate.family
                reason = 'older_same_family'
            })
        }
    }

    foreach ($candidate in @($Candidates | Where-Object { $_.tier -eq 'oi-history' } | Sort-Object @{ Expression = { $_['lastWriteUtc'] }; Descending = $true })) {
        Add-SelectedCandidate -Candidate $candidate -MaxBytes $PayloadBudgetBytes -TotalBytes ([ref] $totalBytes) -Selected $selected -Omitted $omitted
    }

    return [ordered]@{
        selected = @($selected.ToArray())
        omitted = @($omitted.ToArray())
        totalBytes = $totalBytes
    }
}

function Copy-SeedFile {
    param([string] $SourceRoot, [string] $PayloadRoot, [string] $RelativePath, [long] $MaxBytes = [long]::MaxValue)
    $source = Assert-SafeChildPath -Root $SourceRoot -Target (Join-Path $SourceRoot $RelativePath)
    if (-not (Test-Path -LiteralPath $source -PathType Leaf)) { return $null }
    $target = Assert-SafeChildPath -Root $PayloadRoot -Target (Join-Path $PayloadRoot $RelativePath)
    if ((Get-Item -LiteralPath $source).Length -gt $MaxBytes) {
        Write-Warning "Skipping cache seed file above the remaining budget: $RelativePath"
        return $null
    }
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target)) | Out-Null
    try {
        Copy-Item -LiteralPath $source -Destination $target
    } catch [System.IO.IOException] {
        if (Test-Path -LiteralPath $target -PathType Leaf) {
            Remove-Item -LiteralPath $target -Force
        }
        Write-Warning "Skipping locked cache seed file: $RelativePath"
        return $null
    }
    $item = Get-Item -LiteralPath $target
    if ($item.Length -gt $MaxBytes) {
        Remove-Item -LiteralPath $target -Force
        Write-Warning "Skipping cache seed file grown during copy: $RelativePath"
        return $null
    }
    return [ordered]@{
        path = (Convert-ToManifestPath -RelativePath $RelativePath)
        bytes = [long] $item.Length
        sha256 = Get-Sha256Hex -Path $target
    }
}

if ($MaxBytes -lt 0) { throw 'MaxBytes must be non-negative.' }

function Get-TreeBytes {
    param([string] $Root)
    [long] $bytes = 0
    if (-not (Test-Path -LiteralPath $Root -PathType Container)) { return 0 }
    Get-ChildItem -LiteralPath $Root -Recurse -File | ForEach-Object { $bytes += [long] $_.Length }
    return $bytes
}

function Get-ManifestReserveBytes {
    param([long] $MaxBytes, [object[]] $Files = @())
    $oneMiB = 1024 * 1024
    $onePercent = [long] [Math]::Ceiling([double] $MaxBytes * 0.01)
    $base = [Math]::Min([long] (4 * $oneMiB), [Math]::Max([long] (256 * 1024), $onePercent))
    if (-not $Files.Count) { return $base }
    # Reserve the selected paths/hashes too: many small files exceed a percentage-only allowance.
    $entries = @($Files | ForEach-Object { [ordered]@{
        path = (Convert-ToManifestPath -RelativePath $_.relativePath)
        bytes = [long] $_.bytes
        sha256 = ('0' * 64)
    } })
    $json = ConvertTo-Json -InputObject $entries -Depth 4
    return $base + [Text.Encoding]::UTF8.GetByteCount($json)
}

function Get-Summary {
    param([object[]] $Items)
    $summary = [ordered]@{}
    foreach ($item in $Items) {
        $key = "$($item.tier)/$($item.family)"
        if (-not $summary.Contains($key)) {
            $summary[$key] = [ordered]@{ tier = $item.tier; family = $item.family; count = 0; bytes = 0 }
        }
        $summary[$key].count = [int] $summary[$key].count + 1
        $summary[$key].bytes = [long] $summary[$key].bytes + [long] $item.bytes
    }
    return @($summary.Values | Sort-Object @{ Expression = { $_['tier'] }; Ascending = $true }, @{ Expression = { $_['family'] }; Ascending = $true })
}

$desktopRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$allowedBuildRoot = Join-Path $desktopRoot 'build'
if ($RequireFreshOi) {
    if (-not $SourceCacheRoot) { throw 'Commercial build requires a current factual OI cache seed source.' }
    $oiMetadataPath = Join-Path $SourceCacheRoot 'latest\derived\all\market_option_chain_raw\metadata.json'
    $oiRawPath = Join-Path $SourceCacheRoot 'latest\derived\all\market_option_chain_raw\latest.parquet'
    if (-not (Test-Path -LiteralPath $oiMetadataPath -PathType Leaf)) {
        throw 'Commercial build requires a persisted RAW option-chain snapshot.'
    }
    if (-not (Test-Path -LiteralPath $oiRawPath -PathType Leaf)) {
        throw 'Commercial build requires the RAW option-chain data file.'
    }
    $oiMetadata = Get-Content -Raw -LiteralPath $oiMetadataPath | ConvertFrom-Json
    [long] $marketTimestampNs = $oiMetadata.latest_market_timestamp_ns
    if ($marketTimestampNs -le 0) { throw 'RAW option-chain market timestamp is missing.' }
    $marketTime = [DateTimeOffset]::FromUnixTimeMilliseconds([long] [Math]::Floor($marketTimestampNs / 1000000.0))
    $marketAgeHours = ([DateTimeOffset]::UtcNow - $marketTime).TotalHours
    if ($marketAgeHours -lt -1 -or $marketAgeHours -gt 24) {
        throw "Commercial OI cache seed is not current: last option observation $($marketTime.ToString('o'))."
    }
}
if (-not $DestinationRoot) {
    $DestinationRoot = Join-Path $allowedBuildRoot 'staging\cache-seed'
}

[IO.Directory]::CreateDirectory($allowedBuildRoot) | Out-Null

$files = [System.Collections.Generic.List[object]]::new()
$sourceLabel = ''
$selection = [ordered]@{
    policy = 'canonical latest aggregated/derived/normalized first; public latest/raw second; runtime/views newest one per family; factual OI history last within remaining budget; oversized, older same-family and over-budget files omitted before copy'
    maxBytes = $MaxBytes
    payloadBudgetBytes = [Math]::Max([long] 0, [long] ($MaxBytes - (Get-ManifestReserveBytes -MaxBytes $MaxBytes)))
    candidateCount = 0
    includedCount = 0
    omittedCount = 0
    candidateBytes = 0
    includedBytes = 0
    omittedBytes = 0
    includedSummary = @()
    omittedSummary = @()
}

$seedRoot = Reset-SeedDirectory -AllowedRoot $allowedBuildRoot -Target $DestinationRoot
$payloadRoot = Join-Path $seedRoot 'payload'
[IO.Directory]::CreateDirectory($payloadRoot) | Out-Null

if ($SourceCacheRoot) {
    $sourceRoot = (Resolve-Path -LiteralPath $SourceCacheRoot).Path
    $sourceLabel = Split-Path -Leaf $sourceRoot
    if (-not $PythonExecutable) { $PythonExecutable = Join-Path $desktopRoot '..\packaging\windows\.venv-build\Scripts\python.exe' }
    $excluded = & $PythonExecutable (Join-Path $PSScriptRoot 'validate-oi-seed.py') --removed-venue-paths $sourceRoot
    if ($LASTEXITCODE -ne 0) { throw 'Unable to verify removed-venue provenance of cache seed derivatives.' }
    $script:removedVenuePaths = ConvertFrom-Json -InputObject ($excluded -join "`n")
    $candidates = @(Get-CacheSeedCandidates -SourceRoot $sourceRoot)
    $plan = Select-CacheSeedCandidates -Candidates $candidates -PayloadBudgetBytes ([long] $selection.payloadBudgetBytes)
    $reserve = Get-ManifestReserveBytes -MaxBytes $MaxBytes -Files @($plan.selected)
    $selection.payloadBudgetBytes = [Math]::Max([long] 0, [long] ($MaxBytes - $reserve))
    $plan = Select-CacheSeedCandidates -Candidates $candidates -PayloadBudgetBytes ([long] $selection.payloadBudgetBytes)
    $selection.candidateCount = $candidates.Count
    [long] $candidateBytes = 0
    foreach ($candidate in $candidates) { $candidateBytes += [long] $candidate.bytes }
    $selection.candidateBytes = $candidateBytes

    $includedForSummary = [System.Collections.Generic.List[object]]::new()
    $omittedForSummary = [System.Collections.Generic.List[object]]::new()
    [long] $copiedBytes = 0
    foreach ($candidate in $plan.selected) {
        $entry = Copy-SeedFile -SourceRoot $sourceRoot -PayloadRoot $payloadRoot -RelativePath $candidate.relativePath -MaxBytes ([long] $selection.payloadBudgetBytes - $copiedBytes)
        if ($entry) {
            $files.Add($entry)
            $copiedBytes += [long] $entry.bytes
            $candidate.bytes = [long] $entry.bytes
            $includedForSummary.Add($candidate)
        } else {
            $copyFailure = [ordered]@{ path = $candidate.path; bytes = [long] $candidate.bytes; tier = $candidate.tier; family = $candidate.family; reason = 'copy_failed_or_current_size_exceeds_budget' }
            $omittedForSummary.Add($copyFailure)
        }
    }
    foreach ($candidate in $plan.omitted) { $omittedForSummary.Add($candidate) }
    $script:includedForSummary = @($includedForSummary.ToArray())
    $script:omittedForSummary = @($omittedForSummary.ToArray())
} else {
    $script:includedForSummary = @()
    $script:omittedForSummary = @()
}

if ($RequireFreshOi) {
    if (-not (Test-Path -LiteralPath (Join-Path $payloadRoot 'latest\derived\all\market_option_chain_raw\latest.parquet') -PathType Leaf)) {
        throw 'Commercial OI seed omitted the RAW option-chain data file.'
    }
    if (-not $PythonExecutable) { $PythonExecutable = Join-Path $desktopRoot '..\packaging\windows\.venv-build\Scripts\python.exe' }
    if (-not (Test-Path -LiteralPath $PythonExecutable -PathType Leaf)) { throw 'Commercial OI seed validation requires the build Python environment.' }
    & $PythonExecutable (Join-Path $PSScriptRoot 'validate-oi-seed.py') $payloadRoot
    if ($LASTEXITCODE -ne 0) { throw 'Commercial OI seed does not cover every discovered option underlying.' }
}

$totalBytes = [long] 0
foreach ($file in $files) {
    $totalBytes += [long] $file['bytes']
}
if ($totalBytes -gt $MaxBytes) {
    throw "Cache seed is $totalBytes bytes, above the OptionMesh installer maximum of $MaxBytes bytes."
}

$selection.includedCount = $files.Count
$selection.omittedCount = @($script:omittedForSummary).Count
$selection.includedBytes = $totalBytes
[long] $omittedBytes = 0
foreach ($file in @($script:omittedForSummary)) { $omittedBytes += [long] $file.bytes }
$selection.omittedBytes = $omittedBytes
$selection.includedSummary = Get-Summary -Items @($script:includedForSummary)
$selection.omittedSummary = Get-Summary -Items @($script:omittedForSummary)

$manifest = [ordered]@{
    version = 1
    createdAtUtc = [DateTime]::UtcNow.ToString('o')
    source = if ($SourceCacheRoot) { $sourceLabel } else { 'none' }
    totalBytes = $totalBytes
    fileCount = $files.Count
    files = @($files.ToArray())
    selection = $selection
}
$manifestJson = $manifest | ConvertTo-Json -Depth 8
[IO.File]::WriteAllText((Join-Path $seedRoot 'cache-seed-manifest.json'), $manifestJson, [Text.UTF8Encoding]::new($false))
$treeBytes = Get-TreeBytes -Root $seedRoot
if ($treeBytes -gt $MaxBytes) {
    throw "Cache seed tree is $treeBytes bytes, above the OptionMesh installer maximum of $MaxBytes bytes."
}
Write-Host "Cache seed files: $($files.Count)"
Write-Host "Cache seed bytes: $totalBytes"
Write-Host "Cache seed tree bytes: $treeBytes"
Write-Host "Cache seed omitted files: $($selection.omittedCount)"
Write-Host "Cache seed omitted bytes: $($selection.omittedBytes)"
