import logging
import queue
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime

from core.contracts import TriggerEvent

logger = logging.getLogger("vision_runtime.gateway")
NETWORK_WHITELIST_SOURCES = {"TCP", "WEB"}


class TriggerGateway:
    def __init__(
        self,
        trigger_queue: queue.Queue,
        debounce_ms: float = 10.0,
        min_interval_ms: float = 0.0,
        high_priority_cooldown_ms: float = 0.0,
        high_priority_sources: set[str] | None = None,
        low_priority_sources: set[str] | None = None,
        ip_whitelist: set[str] | None = None,
        on_overflow: Callable[[TriggerEvent], None] | None = None,
    ):
        self.trigger_queue = trigger_queue
        self.debounce_ms = max(debounce_ms, 0.0)
        self.min_interval_ms = max(min_interval_ms, 0.0)
        self.high_priority_cooldown_ms = max(high_priority_cooldown_ms, 0.0)
        self.high_priority_sources = high_priority_sources or set()
        self.low_priority_sources = low_priority_sources or set()
        # Empty whitelist means disabled; non-empty set enforces allowlist.
        self.ip_whitelist = set(ip_whitelist) if ip_whitelist else None
        self.last_accept_ts = 0.0
        self._last_high_pri_ts = 0.0
        self._lock = threading.Lock()
        self.on_overflow = on_overflow
        self._seq = 0
        self._accepting = True

    def _can_accept(self, source: str, remote_ip: object | None, now: float) -> bool:
        """Check admission rules while the gateway lock is held."""
        if not self._accepting:
            logger.debug("Reject trigger while gateway is paused: %s", source)
            return False
        if self.ip_whitelist is not None and source in NETWORK_WHITELIST_SOURCES:
            remote_ip_str = self._normalize_ip(remote_ip)
            if remote_ip_str not in self.ip_whitelist:
                logger.debug("Reject trigger from disallowed IP %s", remote_ip)
                return False

        if (
            self.min_interval_ms
            and (now - self.last_accept_ts) * 1000 < self.min_interval_ms
        ):
            logger.debug("Global min interval drop from %s", source)
            return False

        if self.debounce_ms and (now - self.last_accept_ts) * 1000 < self.debounce_ms:
            logger.debug("Debounce drop from %s", source)
            return False

        if self._is_low_priority_blocked(now, source):
            logger.debug(
                "Low priority blocked during high priority cooldown: %s", source
            )
            return False
        return True

    def _enqueue(self, event: TriggerEvent) -> tuple[bool, TriggerEvent | None]:
        try:
            self.trigger_queue.put_nowait(event)
            return True, None
        except queue.Full:
            pass

        # A consumer may already have removed the oldest item.
        try:
            dropped = self.trigger_queue.get_nowait()
        except queue.Empty:
            dropped = None
        else:
            self.trigger_queue.task_done()

        try:
            self.trigger_queue.put_nowait(event)
            return True, dropped
        except queue.Full:
            logger.warning("Trigger queue still full, drop %s", event.source)
            return False, dropped

    def report_raw_trigger(
        self,
        source: str,
        payload: object | None = None,
        remote_ip: object | None = None,
    ) -> bool:
        now = time.perf_counter()
        with self._lock:
            if not self._can_accept(source, remote_ip, now):
                return False

            next_seq = self._seq + 1
            event = TriggerEvent(
                trigger_seq=next_seq,
                source=source,
                triggered_at=datetime.now(UTC),
                monotonic_ms=int(now * 1000),
                payload=payload,
            )

            accepted, dropped = self._enqueue(event)
            if accepted:
                self._seq = next_seq
                self.last_accept_ts = now
                if source in self.high_priority_sources:
                    self._last_high_pri_ts = now

        if dropped is not None and self.on_overflow is not None:
            try:
                self.on_overflow(dropped)
            except Exception:
                logger.exception("Trigger overflow callback failed")

        if dropped is not None and accepted:
            logger.warning(
                "Trigger queue full, dropping oldest and accepting %s", source
            )
        return accepted

    def _is_low_priority_blocked(self, now: float, source: str) -> bool:
        if not self.high_priority_sources or self.high_priority_cooldown_ms <= 0:
            return False
        if source in self.high_priority_sources:
            return False
        if self.low_priority_sources and source not in self.low_priority_sources:
            return False
        if self._last_high_pri_ts <= 0:
            return False
        return (now - self._last_high_pri_ts) * 1000 < self.high_priority_cooldown_ms

    def reset(self):
        with self._lock:
            self.last_accept_ts = 0.0
            self._last_high_pri_ts = 0.0
            self._seq = 0

    def set_accepting(self, enabled: bool):
        with self._lock:
            self._accepting = bool(enabled)

    @property
    def accepting(self) -> bool:
        with self._lock:
            return self._accepting

    @staticmethod
    def _normalize_ip(remote_ip: object) -> str:
        if isinstance(remote_ip, tuple) and remote_ip:
            return str(remote_ip[0])
        return str(remote_ip) if remote_ip is not None else ""


__all__ = ["TriggerGateway"]
