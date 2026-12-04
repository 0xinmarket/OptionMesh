from __future__ import annotations

from pathlib import Path


SPEC = Path(__file__).resolve().parents[1] / "packaging" / "python" / "optionmesh-engine.spec"


def _spec_text() -> str:
    return SPEC.read_text(encoding="utf-8")


def test_pyinstaller_spec_keeps_collection_targeted() -> None:
    text = _spec_text()

    assert "collect_all" not in text
    assert "collect_submodules" not in text
    assert '"pytest"' in text
    assert '"tests"' in text
    assert '"frontend-v2"' in text
    assert '"pyarrow/include/"' in text
    assert '"pyarrow/tests/"' in text


def test_pyinstaller_spec_includes_scipy_array_api_numpy_runtime_imports() -> None:
    text = _spec_text()

    required = {
        "scipy._external.array_api_compat.common._fft",
        "scipy._external.array_api_compat.common._linalg",
        "scipy._external.array_api_compat.numpy.fft",
        "scipy._external.array_api_compat.numpy.linalg",
    }
    for module in required:
        assert f'"{module}"' in text

    assert "scipy._external.array_api_compat.cupy" not in text
    assert "scipy._external.array_api_compat.dask" not in text
    assert "scipy._external.array_api_compat.torch" not in text
