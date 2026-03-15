from __future__ import annotations

import threading
from copy import deepcopy
from datetime import datetime, timedelta, timezone


class TTLCache:
    def __init__(self, ttl: timedelta, max_items: int = 0):
        self._ttl = ttl
        self._max_items = max_items
        self._data: dict[str, tuple[datetime, object]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    def _evict_expired(self, now: datetime) -> None:
        while self._data:
            oldest_key = next(iter(self._data))
            expires_at, _ = self._data[oldest_key]
            if expires_at > now:
                break
            self._data.pop(oldest_key, None)

    def get(self, key: str) -> object | None:
        with self._lock:
            cached = self._data.get(key)
            if not cached:
                return None
            expires_at, payload = cached
            if expires_at <= self._now():
                self._data.pop(key, None)
                return None
            return deepcopy(payload)

    def set(self, key: str, value: object) -> None:
        with self._lock:
            now = self._now()
            self._evict_expired(now)
            if key in self._data:
                self._data.pop(key, None)
            if self._max_items > 0:
                while len(self._data) >= self._max_items:
                    oldest_key = next(iter(self._data))
                    self._data.pop(oldest_key, None)
            self._data[key] = (now + self._ttl, deepcopy(value))

    def get_or_set(self, key: str, factory) -> object:
        with self._lock:
            cached = self._data.get(key)
            if cached:
                expires_at, payload = cached
                if expires_at > self._now():
                    return deepcopy(payload)
                self._data.pop(key, None)
            value = factory()
            now = self._now()
            self._evict_expired(now)
            self._data[key] = (now + self._ttl, deepcopy(value))
            return deepcopy(value)

    def invalidate(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._data.clear()
            else:
                self._data.pop(key, None)
