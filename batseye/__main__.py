"""``python -m batseye``: start the engine and dashboard."""
from __future__ import annotations

import argparse
import logging
import logging.handlers
import sys
import threading
import webbrowser

import cv2


def port_in_use(host: str, port: int) -> bool:
    """True if something is already accepting connections on host:port.

    Connecting (rather than binding) ignores sockets of a copy that just
    exited, which linger in TIME_WAIT for a minute.
    """
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def running_version(url: str) -> str:
    import json
    import urllib.request
    try:
        with urllib.request.urlopen(url + "/api/version", timeout=2) as r:
            return json.loads(r.read()).get("version", "")
    except Exception:
        try:
            with urllib.request.urlopen(url + "/api/state", timeout=3) as r:
                return json.loads(r.read()).get("version", "")
        except Exception:
            return ""


def ask_to_close(url: str) -> bool:
    import urllib.request
    try:
        req = urllib.request.Request(url + "/api/shutdown", data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=3):
            return True
    except Exception:
        return False


def wait_port_free(host: str, port: int, timeout: float) -> bool:
    import time
    end = time.time() + timeout
    while time.time() < end:
        if not port_in_use(host, port):
            time.sleep(1.0)  # let the cameras be released
            return True
        time.sleep(0.25)
    return False


def setup_logging(log_dir):
    """Full detail to data/logs/batseye.log; only warnings on the console."""
    log_dir.mkdir(parents=True, exist_ok=True)
    fh = logging.handlers.RotatingFileHandler(log_dir / "batseye.log", maxBytes=2_000_000, backupCount=2,
                                              encoding="utf-8")
    fh.setLevel(logging.INFO)
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    ch = logging.StreamHandler()
    ch.setLevel(logging.WARNING)
    ch.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    root = logging.getLogger("batseye")
    root.setLevel(logging.INFO)
    root.handlers[:] = [fh, ch]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="batseye", description="Real-time stereo depth dashboard")
    ap.add_argument("--source", choices=["live", "synthetic", "replay", "synthetic-board"], default="live",
                    help="live webcams (default), the synthetic demo scene, a recording, or a virtual "
                         "calibration board for rehearsing the calibration wizard")
    ap.add_argument("--replay", metavar="DIR", help="recording folder for --source replay (default: newest)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--threads", type=int, default=0, help="OpenCV threads (0 = all cores)")
    ap.add_argument("--restart", action="store_true", help="replace a running BatsEye even of the same version")
    ap.add_argument("--self-test", action="store_true", help="open each camera once at startup and log the result")
    args = ap.parse_args(argv)

    import uvicorn

    from . import __version__
    from .capture.camera import device_names
    from .config import DATA_DIR
    from .engine import Engine

    url = f"http://{args.host}:{args.port}"
    if port_in_use(args.host, args.port):
        running = running_version(url)
        if running == __version__ and not args.restart:
            print(f"\n  BatsEye {running} is already running at {url}. Opening it instead of starting a second copy.\n")
            if not args.no_browser:
                webbrowser.open(url)
            return 1
        print(f"\n  Another BatsEye ({running or 'unknown version'}) is running. Asking it to close...")
        if not (ask_to_close(url) and wait_port_free(args.host, args.port, 10)):
            print("  It didn't close. Close the other BatsEye window (or end python.exe in Task Manager), "
                  "then run this again.\n")
            return 1

    setup_logging(DATA_DIR / "logs")
    log = logging.getLogger("batseye")
    log.info("BatsEye %s | Python %s | OpenCV %s | %s", __version__, sys.version.split()[0], cv2.__version__,
             sys.platform)
    from .capture.host import HOST
    from .server.app import create_app

    # Every camera call runs on THIS (main) thread: DirectShow refused opens
    # from worker threads on the development laptop.
    HOST.claim()
    names = device_names()
    if names:
        log.info("cameras (DirectShow order): %s", "; ".join(f"{i}={n}" for i, n in enumerate(names)))

    if args.threads:
        cv2.setNumThreads(args.threads)
    cv2.setUseOptimized(True)

    engine = Engine()
    if args.source == "live" and args.self_test:
        self_test(engine, names, log)
    engine.start(args.source, args.replay)
    app = create_app(engine)
    server = uvicorn.Server(uvicorn.Config(app, host=args.host, port=args.port, log_level="warning"))
    app.state.request_exit = lambda: setattr(server, "should_exit", True)
    web = threading.Thread(target=server.run, daemon=True, name="web")
    web.start()
    print(f"\n  BatsEye running at {url}   (Ctrl+C to stop)\n")
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    stop = threading.Event()
    try:
        while web.is_alive():  # the main thread serves camera calls until the server exits
            HOST.serve_until(stop, web)
    except KeyboardInterrupt:
        print("\n  Stopping BatsEye...")
    finally:
        server.should_exit = True
        try:
            engine.stop()
            web.join(timeout=5)
        except KeyboardInterrupt:  # a second Ctrl+C while shutting down
            pass


def self_test(engine, names, log):
    """Open the chosen pair once on the main thread and once from a worker
    thread, and log the outcome. Takes a few seconds; settles any doubt about
    where camera opens work on this machine."""
    from .capture.camera import open_capture, resolve_pair

    cfg = engine.store.cfg.camera
    li, ri, how = resolve_pair(cfg, names)
    results = {}

    def attempt(label, idx):
        cap, backend = open_capture(idx, cfg, attempts=1, names=names)
        results[label] = f"{'OK via ' + backend if cap is not None else 'FAILED'}"
        if cap is not None:
            cap.release()

    for idx in (li, ri):
        attempt(f"camera {idx} on main thread", idx)
    t = threading.Thread(target=attempt, args=(f"camera {li} on worker thread", li), name="selftest")
    t.start()
    t.join(timeout=30)
    log.info("self-test (%s pair %d/%d): %s", how, li, ri, "; ".join(f"{k}: {v}" for k, v in results.items()))


if __name__ == "__main__":
    sys.exit(main())
