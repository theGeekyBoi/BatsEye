"""Lightweight per-stage timing with rolling median / p95."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager

import numpy as np


class StageTimer:
    def __init__(self, window: int = 120):
        self.window = window
        self._lock = threading.Lock()
        self._data: dict[str, deque] = defaultdict(lambda: deque(maxlen=window))
        self._frames: deque[float] = deque(maxlen=window)

    @contextmanager
    def stage(self, name: str):
        t0 = time.perf_counter()
        try:
            yield
        finally:
            self.add(name, (time.perf_counter() - t0) * 1000.0)

    def add(self, name: str, ms: float) -> None:
        with self._lock:
            self._data[name].append(ms)

    def tick(self) -> None:
        with self._lock:
            self._frames.append(time.perf_counter())

    def fps(self) -> float:
        with self._lock:
            f = list(self._frames)
        if len(f) < 2:
            return 0.0
        span = f[-1] - f[0]
        return (len(f) - 1) / span if span > 0 else 0.0

    def summary(self) -> dict[str, dict[str, float]]:
        with self._lock:
            items = {k: list(v) for k, v in self._data.items()}
        out = {}
        for k, v in items.items():
            if v:
                a = np.asarray(v)
                out[k] = {"p50": float(np.median(a)), "p95": float(np.percentile(a, 95)), "last": float(a[-1])}
        return out

    def reset(self) -> None:
        with self._lock:
            self._data.clear()
            self._frames.clear()
