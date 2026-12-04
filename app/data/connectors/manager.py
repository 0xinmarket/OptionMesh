"""Long-lived public connector instances shared by independent modules."""
from __future__ import annotations

from threading import RLock, Thread

from app.data.connectors import CONNECTOR_TYPES
from app.data.connectors.base_connector import BaseConnector, ConnectorError


class ConnectorManager:
    def __init__(self) -> None:
        self._connectors: dict[str, BaseConnector] = {}
        self._lock = RLock()
        self._stopping = False

    @property
    def stopping(self) -> bool:
        with self._lock:
            return self._stopping

    def start(self) -> None:
        with self._lock:
            self._stopping = False

    def request_stop(self) -> None:
        with self._lock:
            self._stopping = True
            for connector in self._connectors.values():
                connector.request_stop()

    def public(self, exchange: str) -> BaseConnector:
        with self._lock:
            connector = self._connectors.get(exchange)
            if connector is None:
                if self._stopping:
                    raise ConnectorError("Public connectors are stopping.")
                connector = CONNECTOR_TYPES[exchange]({})
                self._connectors[exchange] = connector
            return connector

    def reset(self, exchange: str) -> None:
        with self._lock:
            connector = self._connectors.pop(exchange, None)
            if connector is not None:
                close = getattr(connector, "close", None)
                if close:
                    close()

    def close_all(self) -> None:
        with self._lock:
            connectors, self._connectors = list(self._connectors.values()), {}
        errors: dict[int, Exception] = {}

        def close_connector(index: int, connector: BaseConnector) -> None:
            try:
                close = getattr(connector, "close", None)
                if close:
                    close()
            except Exception as error:
                errors[index] = error

        # Independent venues must release their sockets together, not spend
        # the final persistence budget waiting for each peer in turn.
        workers = [Thread(target=close_connector, args=(index, connector), daemon=True,
                          name=f"close-public-connector-{index}")
                   for index, connector in enumerate(connectors)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        if errors:
            raise errors[min(errors)]


CONNECTORS = ConnectorManager()
