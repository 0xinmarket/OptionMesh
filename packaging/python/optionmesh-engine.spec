# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path


project_root = Path(SPECPATH).parents[1]

# Let PyInstaller's bundled hooks collect native binaries for numpy/pandas/scipy
# and pyarrow. Keep only imports that are selected dynamically by runtime
# configuration or pandas' parquet engine discovery.
hiddenimports = [
    "app.api",
    "pyarrow._dataset",
    "pyarrow._fs",
    "pyarrow._parquet",
    "pyarrow.compute",
    "pyarrow.dataset",
    "pyarrow.fs",
    "pyarrow.parquet",
    "scipy._external.array_api_compat._internal",
    "scipy._external.array_api_compat.common._aliases",
    "scipy._external.array_api_compat.common._fft",
    "scipy._external.array_api_compat.common._helpers",
    "scipy._external.array_api_compat.common._linalg",
    "scipy._external.array_api_compat.common._typing",
    "scipy._external.array_api_compat.numpy._aliases",
    "scipy._external.array_api_compat.numpy._info",
    "scipy._external.array_api_compat.numpy._typing",
    "scipy._external.array_api_compat.numpy.fft",
    "scipy._external.array_api_compat.numpy.linalg",
    "uvicorn.lifespan.on",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets.websockets_sansio_impl",
]

excludes = [
    "_pytest",
    "pytest",
    "pytest_freezegun",
    "pluggy",
    "py",
    "hypothesis",
    "unittest.mock.tests",
    "numpy.tests",
    "pandas.tests",
    "scipy._lib.tests",
    "scipy.cluster.tests",
    "scipy.constants.tests",
    "scipy.datasets.tests",
    "scipy.fft.tests",
    "scipy.integrate.tests",
    "scipy.interpolate.tests",
    "scipy.io.tests",
    "scipy.linalg.tests",
    "scipy.misc.tests",
    "scipy.ndimage.tests",
    "scipy.odr.tests",
    "scipy.optimize.tests",
    "scipy.signal.tests",
    "scipy.sparse.tests",
    "scipy.spatial.tests",
    "scipy.special.tests",
    "scipy.stats.tests",
    "pyarrow.tests",
    "fastapi.testclient",
    "starlette.testclient",
    "uvicorn.tests",
    "websocket.tests",
    "websockets.tests",
    "tests",
    "conftest",
    "benchmarks",
    "frontend",
    "frontend-v2",
    "node_modules",
]


a = Analysis(
    [str(project_root / "packaging" / "python" / "entrypoint.py")],
    pathex=[str(project_root)],
    binaries=[],
    datas=[],
    hiddenimports=hiddenimports,
    hookspath=[str(project_root / "packaging" / "python" / "hooks")],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

# PyArrow's upstream PyInstaller hook includes its C/C++ development headers
# and test fixtures. OptionMesh only consumes the installed runtime modules.
_excluded_pyarrow_data = ("pyarrow/include/", "pyarrow/tests/")
a.datas = [
    item
    for item in a.datas
    if not item[0].replace("\\", "/").startswith(_excluded_pyarrow_data)
]
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="optionmesh-engine",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)
cli = Analysis(
    [str(project_root / "packaging" / "python" / "cli_entrypoint.py")],
    pathex=[str(project_root)],
    excludes=["app.api", "numpy", "pandas", "scipy", "uvicorn"],
)
cli_exe = EXE(
    PYZ(cli.pure), cli.scripts, [], exclude_binaries=True, name="optionmesh",
    console=True, strip=False, upx=False,
)
coll = COLLECT(
    exe,
    cli_exe,
    a.binaries,
    a.datas,
    cli.binaries,
    cli.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="optionmesh-engine",
)
