param()

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

Add-Type -AssemblyName System.Drawing

function Get-Sha256Hex {
    param([Parameter(Mandatory)] [string] $Path)
    $stream = [IO.File]::OpenRead($Path)
    $algorithm = [Security.Cryptography.SHA256]::Create()
    try {
        return ([BitConverter]::ToString($algorithm.ComputeHash($stream))).Replace('-', '')
    } finally {
        $algorithm.Dispose()
        $stream.Dispose()
    }
}

$desktopRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$repoRoot = (Resolve-Path -LiteralPath (Join-Path $desktopRoot '..')).Path
$sourceSvg = (Resolve-Path -LiteralPath (Join-Path $repoRoot 'branding\icons\desktop-concepts\optionmesh-desktop-a-flux-white.svg')).Path
$iconRoot = Join-Path $desktopRoot 'build\icons'
[IO.Directory]::CreateDirectory($iconRoot) | Out-Null

$sourceCopy = Join-Path $iconRoot 'optionmesh-desktop-flux-white-source.svg'
$pngPath = Join-Path $iconRoot 'optionmesh-desktop-flux-white.png'
$icoPath = Join-Path $iconRoot 'optionmesh-desktop-flux-white.ico'
$manifestPath = Join-Path $iconRoot 'icon-manifest.json'
Copy-Item -LiteralPath $sourceSvg -Destination $sourceCopy -Force

if ((Test-Path -LiteralPath $manifestPath) -and (Test-Path -LiteralPath $pngPath) -and (Test-Path -LiteralPath $icoPath)) {
    $existing = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
    if (
        $existing.sourceSha256 -eq (Get-Sha256Hex -Path $sourceSvg) -and
        $existing.pngSha256 -eq (Get-Sha256Hex -Path $pngPath) -and
        $existing.icoSha256 -eq (Get-Sha256Hex -Path $icoPath)
    ) {
        Write-Host "Reusing verified OptionMesh icons in $iconRoot"
        return
    }
}

$renderer = Join-Path $PSScriptRoot 'render-svg-icon.mjs'
& node $renderer $sourceCopy $pngPath
if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $pngPath)) {
    throw 'Transparent desktop icon rasterization failed.'
}

function New-IconFrame {
    param(
        [Parameter(Mandatory)] [System.Drawing.Image] $Source,
        [Parameter(Mandatory)] [int] $Size
    )
    $bitmap = [System.Drawing.Bitmap]::new($Size, $Size, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $bitmap.SetResolution(96, 96)
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    try {
        $graphics.Clear([System.Drawing.Color]::Transparent)
        $graphics.CompositingMode = [System.Drawing.Drawing2D.CompositingMode]::SourceOver
        $graphics.CompositingQuality = [System.Drawing.Drawing2D.CompositingQuality]::HighQuality
        $graphics.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
        $graphics.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
        $graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::HighQuality
        $graphics.DrawImage($Source, 0, 0, $Size, $Size)
    } finally {
        $graphics.Dispose()
    }
    return $bitmap
}

$source = [System.Drawing.Image]::FromFile($pngPath)
try {
    $sizes = @(16, 20, 24, 32, 40, 48, 64, 128, 256)
    $frames = @()
    foreach ($size in $sizes) {
        $frame = New-IconFrame -Source $source -Size $size
        $stream = [IO.MemoryStream]::new()
        try {
            $frame.Save($stream, [System.Drawing.Imaging.ImageFormat]::Png)
            $frames += ,@($size, $stream.ToArray())
        } finally {
            $stream.Dispose()
            $frame.Dispose()
        }
    }

    $file = [IO.File]::Open($icoPath, [IO.FileMode]::Create, [IO.FileAccess]::Write, [IO.FileShare]::None)
    $writer = [IO.BinaryWriter]::new($file)
    try {
        $writer.Write([uint16]0)
        $writer.Write([uint16]1)
        $writer.Write([uint16]$frames.Count)
        $offset = 6 + (16 * $frames.Count)
        foreach ($entry in $frames) {
            $size = [int]$entry[0]
            $bytes = [byte[]]$entry[1]
            $writer.Write([byte]$(if ($size -ge 256) { 0 } else { $size }))
            $writer.Write([byte]$(if ($size -ge 256) { 0 } else { $size }))
            $writer.Write([byte]0)
            $writer.Write([byte]0)
            $writer.Write([uint16]1)
            $writer.Write([uint16]32)
            $writer.Write([uint32]$bytes.Length)
            $writer.Write([uint32]$offset)
            $offset += $bytes.Length
        }
        foreach ($entry in $frames) { $writer.Write([byte[]]$entry[1]) }
    } finally {
        $writer.Dispose()
        $file.Dispose()
    }

    $manifest = [ordered]@{
        version = 1
        source = 'branding/icons/desktop-concepts/optionmesh-desktop-a-flux-white.svg'
        sourceSha256 = Get-Sha256Hex -Path $sourceSvg
        pngSha256 = Get-Sha256Hex -Path $pngPath
        icoSha256 = Get-Sha256Hex -Path $icoPath
        icoSizes = $sizes
        treatment = 'OptionMesh desktop concept A; transparent exterior, Flux rounded square and white emblem'
    }
    [IO.File]::WriteAllText((Join-Path $iconRoot 'icon-manifest.json'), ($manifest | ConvertTo-Json -Depth 4), [Text.UTF8Encoding]::new($false))
} finally {
    $source.Dispose()
}

Write-Host "Generated official OptionMesh icons in $iconRoot"
