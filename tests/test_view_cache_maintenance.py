import os
from threading import Event, Thread

import pytest

import app.api as api


@pytest.fixture
def views(tmp_path, monkeypatch):
    root = tmp_path / "runtime" / "views"
    root.mkdir(parents=True)
    monkeypatch.setattr(api, "_CHAIN_VIEW_ROOT", root)
    monkeypatch.setattr(api, "_READ_MODEL_ROOT", root)
    monkeypatch.setattr(api, "_queue_view_maintenance", lambda: None)
    monkeypatch.setattr(api, "_chain_view_refreshing", set())
    monkeypatch.setattr(api, "_read_model_inflight", {})
    return root


def put(root, name, stamp, size=10):
    path = root / name
    path.write_bytes(b"x" * size)
    os.utime(path, (stamp, stamp))
    return path


@pytest.mark.parametrize("file_limit,byte_limit", [(2, 1000), (100, 20)])
def test_views_obey_first_budget_keep_recent_and_never_touch_facts(views, monkeypatch, file_limit, byte_limit):
    monkeypatch.setattr(api, "_VIEW_DISK_MAX_FILES", file_limit)
    monkeypatch.setattr(api, "_VIEW_DISK_MAX_BYTES", byte_limit)
    old = put(views, "flow-old.json", 1)
    put(views, "flow-middle.json", 2)
    put(views, "flow-new.json", 3)
    sqlite = put(views.parent, "market_state.sqlite3", 1)
    temporary = put(views, "publication.tmp", 1)
    assert api._prune_persisted_views() == 1
    assert not old.exists()
    assert sqlite.exists() and temporary.exists()
    assert len(list(views.glob("*.json"))) == 2


def test_chain_projection_and_wire_are_evicted_as_one_family(views, monkeypatch):
    monkeypatch.setattr(api, "_VIEW_DISK_MAX_FILES", 1)
    for name in ("chain-old.json", "chain-old.wire.json", "chain-old-volatility.json", "chain-old-volatility.wire.json", "chain-old-compact.json"):
        put(views, name, 1)
    newest = put(views, "flow-new.json", 2)
    assert api._prune_persisted_views() == 5
    assert list(views.glob("*.json")) == [newest]


@pytest.mark.parametrize("kind", ["chain", "read-model"])
def test_active_writer_is_not_waited_on_or_deleted(views, monkeypatch, kind):
    monkeypatch.setattr(api, "_VIEW_DISK_MAX_FILES", 0)
    key = "old"
    path = put(views, "chain-old.json" if kind == "chain" else "old.json", 1)
    lock = api._chain_view_lock("old-writer") if kind == "chain" else api._read_model_lock(key)
    entered, release = Event(), Event()

    def writer():
        with lock:
            entered.set()
            release.wait(5)

    thread = Thread(target=writer)
    thread.start()
    try:
        assert entered.wait(2)
        assert api._prune_persisted_views() == 0
        assert path.exists()
    finally:
        release.set()
        thread.join(2)


def test_refreshing_family_is_retained_until_publication(views, monkeypatch):
    monkeypatch.setattr(api, "_VIEW_DISK_MAX_FILES", 0)
    monkeypatch.setattr(api, "_chain_view_refreshing", {"old"})
    path = put(views, "chain-old.json", 1)
    assert api._prune_persisted_views() == 0 and path.exists()


def test_republication_after_enumeration_invalidates_the_eviction(views, monkeypatch):
    monkeypatch.setattr(api, "_VIEW_DISK_MAX_FILES", 0)
    path = put(views, "chain-old.json", 1)
    lock_getter = api._chain_view_lock

    def republish(key):
        put(views, path.name, 2, size=20)
        return lock_getter(key)

    monkeypatch.setattr(api, "_chain_view_lock", republish)
    assert api._prune_persisted_views() == 0
    assert path.read_bytes() == b"x" * 20


def test_windows_sharing_violation_retains_the_snapshot(views, monkeypatch):
    monkeypatch.setattr(api, "_VIEW_DISK_MAX_FILES", 0)
    path = put(views, "flow-old.json", 1)

    def locked(*args, **kwargs):
        raise PermissionError("Windows reader still has the view open")

    monkeypatch.setattr(type(path), "unlink", locked)
    assert api._prune_persisted_views() == 0 and path.exists()


def test_maintenance_is_single_flight_rate_limited_and_off_response_path(monkeypatch):
    callbacks = []
    monkeypatch.setattr(api, "_view_maintenance_running", False)
    monkeypatch.setattr(api, "_view_maintenance_started", float("-inf"))
    monkeypatch.setattr(api, "monotonic", lambda: 100)

    class Worker:
        def __init__(self, *, target, **kwargs):
            callbacks.append(target)

        def start(self):
            pass

    monkeypatch.setattr(api, "Thread", Worker)
    calls = []
    monkeypatch.setattr(api, "_prune_persisted_views", lambda: calls.append("pruned"))
    api._queue_view_maintenance()
    api._queue_view_maintenance()
    assert len(callbacks) == 1 and calls == []
    callbacks[0]()
    api._queue_view_maintenance()
    assert calls == ["pruned"] and len(callbacks) == 1
    monkeypatch.setattr(api, "monotonic", lambda: 161)
    api._queue_view_maintenance()
    assert len(callbacks) == 2
