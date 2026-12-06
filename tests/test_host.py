"""The main-thread camera host runs submitted calls on its own thread."""
import threading
import time

from batseye.capture.host import DeviceHost


def test_calls_run_on_the_host_thread_and_errors_propagate():
    host = DeviceHost()
    stop = threading.Event()
    ready = threading.Event()
    host_ident = {}

    def run_host():
        host.claim()
        host_ident["id"] = threading.get_ident()
        ready.set()
        host.serve(stop)

    t = threading.Thread(target=run_host)
    t.start()
    ready.wait(2)
    results = []

    def worker():
        results.append(host.call(threading.get_ident))
        try:
            host.call(lambda: 1 / 0)
        except ZeroDivisionError:
            results.append("raised")

    ws = [threading.Thread(target=worker) for _ in range(3)]
    for w in ws:
        w.start()
    for w in ws:
        w.join(5)
    stop.set()
    t.join(2)
    assert results.count(host_ident["id"]) == 3
    assert results.count("raised") == 3
    # after stopping, calls run directly in the caller
    assert host.call(threading.get_ident) == threading.get_ident()


def test_inactive_host_runs_inline():
    host = DeviceHost()
    t0 = time.perf_counter()
    assert host.call(lambda x: x + 1, 1) == 2
    assert time.perf_counter() - t0 < 0.1
