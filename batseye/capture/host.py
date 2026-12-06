"""Run every camera operation on the program's main thread.

On the development laptop (Windows 11, Python 3.14, OpenCV 5.0) DirectShow
opened the webcams from the main thread but refused every open from a worker
thread. All VideoCapture calls (open, read, set, get, release) therefore go
through this host: worker threads submit a function and wait for its result,
and the main thread runs them one at a time.

When no host loop is running (tests, tools), calls simply run in the caller's
thread.
"""
from __future__ import annotations

import queue
import threading
from concurrent.futures import Future
from typing import Any, Callable


class DeviceHost:
    def __init__(self):
        self._q: queue.Queue = queue.Queue()
        self._ident: int | None = None
        self.active = False

    def claim(self) -> None:
        """Mark the current (main) thread as the device thread. Call before
        anything can open a camera; then call serve() on the same thread."""
        self._ident = threading.get_ident()
        self.active = True

    def call(self, fn: Callable[..., Any], *args, **kwargs) -> Any:
        if not self.active or threading.get_ident() == self._ident:
            return fn(*args, **kwargs)
        fut: Future = Future()
        self._q.put((fn, args, kwargs, fut))
        return fut.result()

    def serve_until(self, stop: threading.Event, alive: threading.Thread | None = None) -> None:
        """Serve while ``stop`` is unset and ``alive`` (if given) is running."""
        self._serve(stop, alive, finish=False)

    def serve(self, stop: threading.Event) -> None:
        """Run submitted calls until ``stop`` is set (or Ctrl+C)."""
        self._serve(stop, None, finish=True)

    def _serve(self, stop: threading.Event, alive, finish: bool) -> None:
        if self._ident != threading.get_ident():
            self.claim()
        try:
            while not stop.is_set() and (alive is None or alive.is_alive()):
                try:
                    fn, args, kwargs, fut = self._q.get(timeout=0.1)
                except queue.Empty:
                    continue
                if not fut.set_running_or_notify_cancel():
                    continue
                try:
                    fut.set_result(fn(*args, **kwargs))
                except KeyboardInterrupt as exc:
                    fut.set_exception(exc)
                    raise
                except BaseException as exc:  # noqa: BLE001 - hand every error to the caller
                    fut.set_exception(exc)
        except KeyboardInterrupt:
            finish = True
            raise
        finally:
            if finish or (alive is not None and not alive.is_alive()):
                self.release()

    def release(self) -> None:
        """Stop hosting: queued calls fail, later calls run in their callers' threads."""
        self.active = False
        while True:
            try:
                fn, args, kwargs, fut = self._q.get_nowait()
            except queue.Empty:
                break
            if fut.set_running_or_notify_cancel():
                fut.set_exception(RuntimeError("camera host stopped"))


HOST = DeviceHost()
