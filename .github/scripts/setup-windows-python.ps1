$ErrorActionPreference = 'Stop'
$root = Join-Path $env:RUNNER_TEMP 'optionmesh-cpython-3.12.14'
$archive = Join-Path $root 'cpython.tar.gz'
$url = 'https://github.com/astral-sh/python-build-standalone/releases/download/20260924/cpython-3.12.14%2B20260924-x86_64-pc-windows-msvc-install_only_stripped.tar.gz'
$expected = 'c5bf8edfe858c1df9891be498b5bbc8761d383df5b9790658b088fea4870433a'
New-Item -ItemType Directory -Path $root | Out-Null
curl.exe --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --retry 2 --max-time 120 --output $archive $url
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ine $expected) {
  throw 'The downloaded CPython archive does not match the pinned SHA-256.'
}
tar.exe -xzf $archive -C $root
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$pythonPath = Join-Path $root 'python'
& (Join-Path $pythonPath 'python.exe') -c "import platform, ssl, struct; assert platform.python_version() == '3.12.14' and struct.calcsize('P') == 8; ssl.create_default_context()"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$pythonPath >> $env:GITHUB_PATH
