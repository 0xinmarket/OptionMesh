"""Process-level cache warmer for continuously fresh public market snapshots."""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic
from typing import Callable, Iterable

import pandas as pd

from app.core.config import APP_CONFIG, MARKET_EXCHANGES
from app.core.config import CACHE_ROOT
from app.data.file_lock import InterProcessFileLock
from app.services.market_models import MarketSnapshot
from app.services.market import (
    load_public_quotes,
    multi_asset_refresh_status,
    publish_market_chain_observations,
    publish_market_flow_observations,
    refresh_flow_snapshot,
    schedule_multi_asset_refresh,
)


LOG = logging.getLogger(__name__)


class MarketCollector:
    """Warm the factual cache independently from the currently visible page.

    A browser navigation is therefore only a cache read. Collection failures
    are isolated by symbol and never clear the previous successful snapshot.
    """

    def __init__(
        self,
        symbols: Iterable[str] = ("BTC", "ETH", "SOL"),
        venues: Iterable[str] = MARKET_EXCHANGES,
        interval_seconds: float = max(15.0, float(APP_CONFIG.refresh_seconds)),
        startup_delay_seconds: float = 15.0,
        collect: Callable[..., object] = refresh_flow_snapshot,
        schedule_universe: Callable[[list[str], str, int], None] | None = None,
        writer_lock_path: Path | None = None,
        foreground_quiet_seconds: float = 20.0,
        max_foreground_deferral_seconds: float = 30.0,
        delivery_plan: Callable[[Iterable[str]], dict[str, object]] | None = None,
        acknowledge_reconciliation: Callable[[Iterable[dict[str, object]]], None] | None = None,
        hybrid_trade_routing: bool | None = None,
        after_cycle: Callable[[], None] | None = None,
    ) -> None:
        self.symbols = tuple(dict.fromkeys(str(symbol).upper() for symbol in symbols))
        self.venues = list(dict.fromkeys(str(venue).lower() for venue in venues))
        self.interval_seconds = interval_seconds
        self.startup_delay_seconds = max(0.0, float(startup_delay_seconds))
        self.foreground_quiet_seconds = max(0.0, float(foreground_quiet_seconds))
        self.max_foreground_deferral_seconds = max(
            0.0, float(max_foreground_deferral_seconds)
        )
        self._collect = collect
        self._hybrid_trade_routing = (
            collect is refresh_flow_snapshot
            if hybrid_trade_routing is None
            else bool(hybrid_trade_routing)
        )
        self._delivery_plan = delivery_plan
        self._acknowledge_reconciliation = acknowledge_reconciliation
        self._schedule_universe = schedule_universe
        self.after_cycle = after_cycle
        self.after_chain: Callable[[str, MarketSnapshot], None] | None = None
        self._stop = Event()
        self._lock = Lock()
        self._thread: Thread | None = None
        self._last_cycle_at: str | None = None
        self._last_cycle_seconds: float | None = None
        self._last_success: dict[str, str] = {}
        self._last_error: dict[str, str] = {}
        self._last_error_detail: dict[str, str] = {}
        self._last_observed_at: dict[str, str] = {}
        self._observed_venues: dict[str, list[str]] = {}
        self._observed_rows: dict[str, int] = {}
        self._last_delivery_plan: dict[str, object] = {}
        self._supervisor_restarts = 0
        self._last_fatal_error: str | None = None
        self._last_fatal_error_detail: str | None = None
        self._last_fatal_error_at: str | None = None
        # A newly created collector may run its first warm-up immediately.
        # Only an actual HTTP request starts the foreground quiet period.
        self._last_foreground_at: float | None = None
        self._writer_lock = InterProcessFileLock(
            writer_lock_path or CACHE_ROOT / "runtime" / "collector.lock"
        )
        self._writer = False

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._writer = self._writer_lock.acquire(timeout=0.0)
            if not self._writer:
                LOG.info("Another OPTIONS CRYPTO process owns the public market collector lock")
                return
            self._stop.clear()
            self._thread = Thread(
                target=self._supervise,
                name="public-market-collector",
                daemon=True,
            )
            self._thread.start()

    def request_stop(self) -> None:
        self._stop.set()

    def stop(self, timeout: float = 3.0) -> None:
        self.request_stop()
        with self._lock:
            thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        with self._lock:
            if self._thread is thread and (thread is None or not thread.is_alive()) and self._writer:
                self._writer_lock.release()
                self._writer = False

    def status(self) -> dict[str, object]:
        with self._lock:
            thread = self._thread
            return {
                "running": bool(thread and thread.is_alive() and not self._stop.is_set()),
                "writer": self._writer,
                "symbols": list(self.symbols),
                "venues": list(self.venues),
                "last_cycle_at": self._last_cycle_at,
                "last_cycle_seconds": self._last_cycle_seconds,
                "last_success": dict(self._last_success),
                "last_error": dict(self._last_error),
                "last_error_detail": dict(self._last_error_detail),
                "last_observed_at": dict(self._last_observed_at),
                "observed_venues": {key: list(value) for key, value in self._observed_venues.items()},
                "observed_rows": dict(self._observed_rows),
                "trade_delivery": dict(self._last_delivery_plan),
                "supervisor_restarts": self._supervisor_restarts,
                "last_fatal_error": self._last_fatal_error,
                "last_fatal_error_detail": self._last_fatal_error_detail,
                "last_fatal_error_at": self._last_fatal_error_at,
                "universe_refresh": multi_asset_refresh_status(),
            }

    def _supervise(self) -> None:
        """Keep the collector alive after an unexpected cycle-level failure.

        Per-symbol failures are handled inside ``_run``. Publication, cache,
        pandas or scheduler errors can still happen outside those individual
        futures, however. A daemon thread used to terminate permanently in
        that case, leaving the API process alive while every snapshot became
        stale. The supervisor records the fatal failure and restarts the loop
        with bounded exponential backoff until the process is stopped.
        """
        try:
            while not self._stop.is_set():
                try:
                    self._run()
                    if self._stop.is_set():
                        return
                    raise RuntimeError("Public market collector exited unexpectedly")
                except Exception as error:
                    self._supervisor_restarts += 1
                    self._last_fatal_error = type(error).__name__
                    self._last_fatal_error_detail = str(error)[:500]
                    self._last_fatal_error_at = datetime.now(timezone.utc).isoformat()
                    LOG.exception(
                        "Public market collector failed; restarting (attempt %s)",
                        self._supervisor_restarts,
                    )
                    backoff = min(30.0, max(1.0, 2.0 ** min(self._supervisor_restarts - 1, 4)))
                    if self._stop.wait(backoff):
                        return
        finally:
            # A timed-out join is not an exited writer. Keep ownership until
            # this thread and its collection workers have actually finished.
            with self._lock:
                self._writer_lock.release()
                self._writer = False

    def _current_delivery_plan(self) -> dict[str, object]:
        provider = self._delivery_plan
        if provider is None:
            try:
                from app.services.live_options import PUBLIC_OPTION_TRADE_HUB

                provider = PUBLIC_OPTION_TRADE_HUB.delivery_plan
            except Exception:
                provider = None
        if provider is None:
            return {
                "websocket_primary_venues": [],
                "rest_fallback_venues": list(self.venues),
                "reconciliation_venues": [],
                "rest_trade_venues": list(self.venues),
            }
        try:
            return dict(provider(self.venues))
        except Exception:
            LOG.warning("Unable to build option trade delivery plan", exc_info=False)
            return {
                "websocket_primary_venues": [],
                "rest_fallback_venues": list(self.venues),
                "reconciliation_venues": [],
                "rest_trade_venues": list(self.venues),
            }

    def _acknowledge_rest_gap_fill(self, proofs: Iterable[dict[str, object]]) -> None:
        callback = self._acknowledge_reconciliation
        if callback is None:
            try:
                from app.services.live_options import PUBLIC_OPTION_TRADE_HUB

                callback = PUBLIC_OPTION_TRADE_HUB.acknowledge_reconciliation
            except Exception:
                callback = None
        if callback is not None:
            callback(proofs)

    def note_foreground_activity(self) -> None:
        """Yield collection bandwidth while somebody is using the terminal."""
        with self._lock:
            self._last_foreground_at = monotonic()

    def _foreground_is_active(self) -> bool:
        with self._lock:
            return self._last_foreground_at is not None and (
                monotonic() - self._last_foreground_at < self.foreground_quiet_seconds
            )

    def _run(self) -> None:
        # Let the first browser requests restore persisted snapshots before the
        # network fan-out starts consuming CPU and disk bandwidth. Collection
        # remains independent and begins shortly afterwards.
        if self._stop.wait(self.startup_delay_seconds):
            return
        deferral_started: float | None = None
        while not self._stop.is_set():
            # The rotating long-tail refresh is lower priority than the
            # BTC/ETH/SOL reconciliation cycle. Yield briefly to its CPU-heavy
            # work, but do not wait for the entire catalogue batch to finish.
            # Foreground page loads are latency-sensitive; collection is not.
            # Defer briefly, but never wait for an idle gap indefinitely: the
            # frontend polls more frequently than the old 20-second quiet
            # window and could otherwise starve collection forever.  The
            # default 30-second ceiling protects the complete first-paint and
            # navigation burst before one reconciliation cycle is allowed.
            # The long tail shares the same bounded courtesy delay: it must
            # not starve priority quotes for an entire slow catalogue batch.
            if self._foreground_is_active() or bool(multi_asset_refresh_status().get("running")):
                deferral_started = deferral_started or monotonic()
                deferred_for = monotonic() - deferral_started
                if deferred_for < self.max_foreground_deferral_seconds:
                    self._stop.wait(
                        min(
                            0.5,
                            max(
                                0.05,
                                self.max_foreground_deferral_seconds - deferred_for,
                            ),
                        )
                    )
                    continue
            deferral_started = None
            started = monotonic()
            since = int((datetime.now(timezone.utc) - timedelta(days=1)).timestamp() * 1000)
            def warm_quotes() -> None:
                try:
                    load_public_quotes()
                except Exception:
                    LOG.warning("Public quote cache warm-up failed", exc_info=False)

            # Header quotes are independent from option prints. A slow public
            # spot provider must not postpone the option collection cycle.
            Thread(target=warm_quotes, name="public-quote-warmer", daemon=True).start()
            fresh_chains: list[pd.DataFrame] = []
            fresh_trades: list[pd.DataFrame] = []
            early_chain_publication = self._collect is refresh_flow_snapshot
            coverage_proofs: list[dict[str, object]] = []
            delivery_plan = self._current_delivery_plan() if self._hybrid_trade_routing else {}
            self._last_delivery_plan = delivery_plan
            rest_trade_venues = list(delivery_plan.get("rest_trade_venues", self.venues))
            universe_scheduled = False

            def schedule_universe_once() -> None:
                nonlocal universe_scheduled
                if universe_scheduled or self._schedule_universe is None or self._stop.is_set():
                    return
                universe_scheduled = True
                try:
                    self._schedule_universe(self.venues, "collector", since)
                except Exception:
                    LOG.warning("Option universe refresh scheduling failed", exc_info=True)

            with ThreadPoolExecutor(
                # Normalization is CPU-heavy Python work. Capping this fan-out
                # keeps the periodic reconciliation cycle from starving API
                # and WebSocket threads while still overlapping venue I/O.
                max_workers=max(1, min(2, len(self.symbols))),
                thread_name_prefix="priority-option-market",
            ) as executor:
                def collect_symbol(symbol: str):
                    if self._stop.is_set():
                        return None
                    kwargs = {}
                    if self._hybrid_trade_routing:
                        kwargs = {"trade_exchanges": rest_trade_venues}
                        if early_chain_publication:
                            kwargs["publish_chain_early"] = True
                    return self._collect(symbol, self.venues, "collector", since, **kwargs)

                futures = {executor.submit(collect_symbol, symbol): symbol for symbol in self.symbols}
                for future in as_completed(futures):
                    symbol = futures[future]
                    if self._stop.is_set():
                        break
                    try:
                        collected = future.result()
                        if (
                            isinstance(collected, tuple)
                            and len(collected) >= 2
                            and hasattr(collected[1], "empty")
                        ):
                            snapshot, trades = collected[0], collected[1]
                            fresh_exchanges = tuple(
                                str(exchange).lower()
                                for exchange in trades.attrs.get("fresh_exchanges", ())
                            ) if not trades.empty else ()
                            for exchange, proof in trades.attrs.get("trade_coverage", {}).items():
                                coverage_proofs.append({**proof, "venue": exchange, "underlying": symbol,
                                    "generation": delivery_plan.get("generation_by_venue", {}).get(exchange),
                                    "gap_revision": delivery_plan.get("gap_revision_by_venue", {}).get(exchange)})
                            has_chain = bool(
                                hasattr(snapshot, "chain")
                                and hasattr(snapshot.chain, "empty")
                                and not snapshot.chain.empty
                            )
                            chain_fresh_exchanges = (
                                snapshot.chain.attrs.get("fresh_exchanges")
                                if has_chain else None
                            )
                            if has_chain and chain_fresh_exchanges is not None and not chain_fresh_exchanges:
                                has_chain = False
                            if has_chain and not early_chain_publication:
                                fresh_chains.append(snapshot.chain)
                            if fresh_exchanges:
                                timestamps = pd.to_datetime(
                                    trades.get("timestamp"), errors="coerce", utc=True
                                ).dropna()
                                if timestamps.empty:
                                    raise RuntimeError("Option trades have no valid timestamp")
                                fresh_trades.append(trades)
                                self._last_observed_at[symbol] = timestamps.max().isoformat()
                                self._observed_rows[symbol] = len(trades)
                                self._observed_venues[symbol] = sorted(set(fresh_exchanges))
                            elif not has_chain:
                                raise RuntimeError("No fresh option chain or option-trade page returned")
                        self._last_success[symbol] = datetime.now(timezone.utc).isoformat()
                        self._last_error.pop(symbol, None)
                        self._last_error_detail.pop(symbol, None)
                    except Exception as error:
                        self._last_error[symbol] = type(error).__name__
                        self._last_error_detail[symbol] = str(error)[:240]
                        LOG.warning(
                            "Background collection failed for %s (%s): %s",
                            symbol,
                            type(error).__name__,
                            str(error)[:240],
                        )
                    # Start the bounded long-tail batch after one priority
                    # result, without waiting for the slowest priority venue.
                    schedule_universe_once()

            # Publish one atomic shared update per cycle. The former loop
            # rewrote the same mixed aliases once per symbol and amplified
            # disk usage without making the browser any fresher.
            if fresh_chains and not self._stop.is_set():
                try:
                    publish_market_chain_observations(self.venues, fresh_chains)
                except Exception:
                    LOG.warning("Shared option-chain publication failed", exc_info=True)
            if fresh_trades and not self._stop.is_set():
                try:
                    publish_market_flow_observations(
                        self.venues,
                        pd.concat(fresh_trades, ignore_index=True),
                        # The WebSocket hub owns the periodic compact snapshot.
                        # Writing Parquet in this latency-sensitive collection
                        # cycle used to stall live publication and the API.
                        persist=False,
                    )
                except Exception:
                    LOG.warning("Shared option-flow publication failed", exc_info=False)
            reconciliation = set(delivery_plan.get("reconciliation_venues", ()))
            reconciled = [proof for proof in coverage_proofs if proof.get("venue") in reconciliation]
            if reconciled:
                self._acknowledge_rest_gap_fill(reconciled)
            # Empty priority lists still need a universe refresh.
            schedule_universe_once()
            self._last_cycle_at = datetime.now(timezone.utc).isoformat()
            self._last_cycle_seconds = round(monotonic() - started, 3)
            if self.after_cycle is not None and not self._stop.is_set():
                Thread(target=self.after_cycle, name="post-market-cycle", daemon=True).start()
            # The universe worker itself is bounded and rotating; it never fans
            # out every symbol at once or blocks this collector loop.
            remaining = max(5.0, self.interval_seconds - (monotonic() - started))
            self._stop.wait(remaining)


MARKET_COLLECTOR = MarketCollector(schedule_universe=schedule_multi_asset_refresh)
