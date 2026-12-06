"""Repeatable speed benchmark: every matcher x filter setting x resolution.

    python tools/benchmark.py                      # synthetic scene
    python tools/benchmark.py --replay data/recordings/20261110-201500

Runs the pipeline stages directly (no threads, no UI) on the same frames for
every configuration, and writes docs/results/benchmark.csv and .md.
"""
from __future__ import annotations

import argparse
import csv
import itertools
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from batseye.capture.sources import ReplaySource  # noqa: E402
from batseye.capture.synthetic import SyntheticSource  # noqa: E402
from batseye.config import ConfigStore  # noqa: E402
from batseye.pipeline import Pipeline  # noqa: E402

OUT = ROOT / "docs" / "results"


def load_frames(args):
    src = ReplaySource(args.replay, realtime=False, loop=False) if args.replay else SyntheticSource(realtime=False)
    frames = []
    for _ in range(args.frames + 5):
        p = src.read()
        if p is None:
            break
        frames.append(p)
    return src, frames


def run(src, frames, mode, width, lr, wls, temporal):
    store = ConfigStore(persist=False)
    store.update({"processing": {"mode": mode, "width": width},
                  "filters": {"lr_check": lr, "wls": wls, "temporal": temporal}})
    p = Pipeline(store)
    p.source = src
    p.calibration = src.calibration
    cfg = store.cfg
    times, errs, valid = [], [], []
    for i, pair in enumerate(frames):
        p._sync(cfg, pair.size)
        t0 = time.perf_counter()
        res = p._depth_frame(pair, cfg)
        dt = (time.perf_counter() - t0) * 1000
        if i >= 5:  # warm-up
            times.append(dt)
            o = res.algos[mode]
            valid.append(o.valid_frac)
            if mode in res.gt:
                errs.append(res.gt[mode]["median_rel_err"])
    a = np.array(times)
    return {
        "algo": mode, "width": width, "lr_check": lr, "wls": wls, "temporal": temporal,
        "ms_p50": round(float(np.median(a)), 2), "ms_p95": round(float(np.percentile(a, 95)), 2),
        "fps": round(1000.0 / float(np.median(a)), 1), "valid": round(float(np.mean(valid)), 3),
        "median_rel_err": round(float(np.mean(errs)), 4) if errs else "",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--replay", help="recording folder (default: synthetic scene)")
    ap.add_argument("--frames", type=int, default=60)
    ap.add_argument("--widths", default="480,640")
    args = ap.parse_args()
    src, frames = load_frames(args)
    if src.calibration is None:
        sys.exit("This recording has no calibration.yaml; record after calibrating.")
    print(f"OpenCV {cv2.__version__}, {cv2.getNumThreads()} threads, {len(frames)} frames\n")
    rows = []
    widths = [int(w) for w in args.widths.split(",")]
    for algo, width, (lr, wls) in itertools.product(["bm", "sgbm"], widths, [(False, False), (True, False), (True, True)]):
        r = run(src, frames, algo, width, lr, wls, True)
        rows.append(r)
        print(f"  {algo:4s} {width:4d}px lr={int(lr)} wls={int(wls)}  {r['ms_p50']:6.1f} ms  {r['fps']:5.1f} fps"
              f"  valid {r['valid']:.2f}  err {r['median_rel_err']}")
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "benchmark.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    lines = ["| Algorithm | Width | LR check | WLS | Median ms | p95 ms | fps | Valid | Error vs truth |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        err = f"{100 * r['median_rel_err']:.2f}%" if r["median_rel_err"] != "" else "n/a"
        lines.append(f"| {r['algo'].upper()} | {r['width']} | {'yes' if r['lr_check'] else 'no'} | "
                     f"{'yes' if r['wls'] else 'no'} | {r['ms_p50']} | {r['ms_p95']} | {r['fps']} | "
                     f"{100 * r['valid']:.0f}% | {err} |")
    (OUT / "benchmark.md").write_text("\n".join(lines) + "\n")
    print(f"\nWrote {OUT / 'benchmark.csv'} and benchmark.md")


if __name__ == "__main__":
    main()
