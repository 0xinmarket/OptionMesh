param()

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
Add-Type -AssemblyName System.Drawing

$desktopRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$iconRoot = Join-Path $desktopRoot 'build\icons'
$pngPath = (Resolve-Path -LiteralPath (Join-Path $iconRoot 'optionmesh-desktop-flux-white.png')).Path
$icoPath = (Resolve-Path -LiteralPath (Join-Path $iconRoot 'optionmesh-desktop-flux-white.ico')).Path
$sourcePath = (Resolve-Path -LiteralPath (Join-Path $iconRoot 'optionmesh-desktop-flux-white-source.svg')).Path

$svg = Get-Content -Raw -LiteralPath $sourcePath
if ($svg -match '<text\b' -or $svg -match 'wordmark|lockup|signature') { throw 'Desktop icon source must not contain a wordmark' }

$image = [System.Drawing.Bitmap]::FromFile($pngPath)
try {
    if ($image.Width -ne 1024 -or $image.Height -ne 1024) { throw 'Windows icon PNG must be 1024x1024' }
    foreach ($point in @(@(0, 0), @(1023, 0), @(0, 1023), @(1023, 1023))) {
        if ($image.GetPixel($point[0], $point[1]).A -ne 0) { throw 'Windows icon PNG corners must be transparent' }
    }
} finally {
    $image.Dispose()
}

$bytes = [IO.File]::ReadAllBytes($icoPath)
if ($bytes.Length -lt 6) { throw 'ICO file is truncated' }
$count = [BitConverter]::ToUInt16($bytes, 4)
$sizes = @()
for ($index = 0; $index -lt $count; $index++) {
    $width = [int]$bytes[6 + (16 * $index)]
    if ($width -eq 0) { $width = 256 }
    $sizes += $width
}
$required = @(16, 20, 24, 32, 40, 48, 64, 128, 256)
foreach ($size in $required) {
    if ($sizes -notcontains $size) { throw "ICO is missing ${size}x${size}" }
}
Write-Host "Icon QA passed: PNG 1024x1024 with transparent corners; ICO sizes $($sizes -join ', ')"
