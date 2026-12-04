from threading import Event

import pytest

from app.data.connectors import manager
from app.data.connectors.base_connector import ConnectorError


def test_shutdown_signals_all_connectors_before_close_and_rejects_late_creation(monkeypatch):
    created = []

    class Connector:
        def __init__(self, _credentials):
            self.stopped = Event()
            created.append(self)

        def request_stop(self):
            self.stopped.set()

        def close(self):
            assert all(connector.stopped.is_set() for connector in created)
            with pytest.raises(ConnectorError, match="stopping"):
                registry.public("late")

    monkeypatch.setattr(manager, "CONNECTOR_TYPES", {name: Connector for name in ("first", "second", "late")})
    registry = manager.ConnectorManager()
    assert not registry.stopping
    first, second = registry.public("first"), registry.public("second")
    registry.request_stop()
    assert registry.stopping
    assert first.stopped.is_set() and second.stopped.is_set()
    assert registry.public("first") is first  # retained metadata remains readable
    registry.close_all()
    assert len(created) == 2
    registry.start()
    assert not registry.stopping
    assert registry.public("first") is not first


def test_reset_remains_reusable_outside_shutdown(monkeypatch):
    class Connector:
        def __init__(self, _credentials):
            self.closed = False

        def close(self):
            self.closed = True

    monkeypatch.setattr(manager, "CONNECTOR_TYPES", {"venue": Connector})
    registry = manager.ConnectorManager()
    old = registry.public("venue")
    registry.reset("venue")
    assert old.closed and registry.public("venue") is not old


@pytest.mark.parametrize("broken", [False, True])
def test_close_all_starts_independent_venues_before_waiting_and_keeps_errors(monkeypatch, broken):
    started = []
    completed = []
    all_started = Event()

    class Connector:
        def __init__(self, _credentials):
            self.stopped = Event()

        def request_stop(self):
            self.stopped.set()

        def close(self):
            assert self.stopped.is_set()
            started.append(self)
            if len(started) == 9:
                all_started.set()
            assert all_started.wait(timeout=1), "One slow venue must not postpone closing the others"
            completed.append(self)
            if broken and self is first:
                raise RuntimeError("first venue close failed")

    names = [f"venue-{index}" for index in range(9)]
    monkeypatch.setattr(manager, "CONNECTOR_TYPES", dict.fromkeys(names, Connector))
    registry = manager.ConnectorManager()
    connectors = [registry.public(name) for name in names]
    first = connectors[0]
    registry.request_stop()
    if broken:
        with pytest.raises(RuntimeError, match="first venue close failed"):
            registry.close_all()
    else:
        registry.close_all()
    assert set(completed) == set(connectors)
    assert registry.stopping
    with pytest.raises(ConnectorError, match="stopping"):
        registry.public(names[0])
