"""Keep viewport subscriptions and asynchronous VI views inside each test."""
from threading import enumerate as running_threads

import pytest


@pytest.fixture
def isolated_vi_view(monkeypatch, tmp_path):
    from app import api
    monkeypatch.setattr(api, "_vi_visible_model", None)
    monkeypatch.setattr(api, "_vi_pending_snapshot", None)
    monkeypatch.setattr(api, "_READ_MODEL_ROOT", tmp_path / "views")
    monkeypatch.setattr(api, "_read_model_memory", {})
    monkeypatch.setattr(api, "_read_model_inflight", {})
    yield
    with api._read_model_guard:
        api._vi_visible_model = None
        api._vi_pending_snapshot = None
        pending = [key for key in api._read_model_inflight
                   if key.startswith(("vi-metrics-", "volatility-index-"))]
    names = {f"read-model-{key[:20]}" for key in pending}
    for worker in running_threads():
        if worker.name in names:
            worker.join(3)
            assert not worker.is_alive(), "VI worker outlived its isolated test"
