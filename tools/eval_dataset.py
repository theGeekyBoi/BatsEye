"""Algorithm quality on the Middlebury 2014 stereo dataset (ground-truth disparity).

Download some scenes (e.g. the quarter-resolution "Q" training set, or "-perfect"
scenes) from the Middlebury stereo site and unzip them so each scene folder
holds im0.png, im1.png, disp0GT.pfm (or disp0.pfm) and calib.txt:

    python tools/eval_dataset.py path/to/middlebury

Reports, per matcher and filter setting:
  bad-2.0 : share of pixels whose disparity is off by more than 2 px
  avgerr  : mean absolute disparity error (px)
  density : share of pixels with a result
Errors are measured only where the matcher produced a value; density shows how
many pixels that is. Writes docs/results/middlebury.csv and .md.
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from batseye.config import AppConfig  # noqa: E402
from batseye.stereo.filters import WLS, refine  # noqa: E402
from batseye.stereo.matchers import build_matcher  # noqa: E402

OUT = ROOT / "docs" / "results"


def read_pfm(path: Path) -> np.ndarray:
    with path.open("rb") as fh:
        header = fh.readline().decode().strip()
        dims = fh.readline().decode().strip()
        while dims.startswith("#"):
            dims = fh.readline().decode().strip()
        w, h = map(int, dims.split())
        scale = float(fh.readline().decode().strip())
        data = np.fromfile(fh, "<f" if scale < 0 else ">f")
    ch = 3 if header == "PF" else 1
    img = data.reshape(h, w, ch) if ch == 3 else data.reshape(h, w)
    img = np.flipud(img).astype(np.float32)
    img[np.isinf(img)] = np.nan
    return img


def ndisp_from_calib(path: Path) -> int:
    m = re.search(r"ndisp=(\d+)", path.read_text())
    return int(m.group(1)) if m else 128


def evaluate(scene: Path, algo: str, lr: bool, wls: bool) -> dict:
    gl = cv2.imread(str(scene / "im0.png"), cv2.IMREAD_GRAYSCALE)
    gr = cv2.imread(str(scene / "im1.png"), cv2.IMREAD_GRAYSCALE)
    gt_file = scene / "disp0GT.pfm" if (scene / "disp0GT.pfm").exists() else scene / "disp0.pfm"
    gt = read_pfm(gt_file)
    nd = int(np.ceil(ndisp_from_calib(scene / "calib.txt") / 16.0) * 16)
    cfg = AppConfig()
    m = build_matcher(algo, cfg, nd)
    raw_l, raw_r = m.compute(gl, gr, with_right=lr or wls)
    fc = cfg.filters.model_copy(update={"lr_check": lr})
    w = WLS(m.left, fc.wls_lambda, fc.wls_sigma) if wls else None
    d, measured = refine(raw_l, raw_r, gl, fc, nd, w)
    d = d.copy()
    d[~measured] = float('nan')  # score only pixels backed by a real match
    has_gt = ~np.isnan(gt)
    has_gt[:, :nd] = False  # no matcher can produce values in the left band
    has_d = has_gt & ~np.isnan(d)
    err = np.abs(d[has_d] - gt[has_d])
    return {"scene": scene.name, "algo": algo, "lr_check": lr, "wls": wls,
            "bad2": round(float((err > 2).mean()), 4), "avgerr": round(float(err.mean()), 3),
            "density": round(float(has_d.sum() / has_gt.sum()), 4)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=Path)
    args = ap.parse_args()
    scenes = sorted(p.parent for p in args.root.rglob("im0.png") if (p.parent / "calib.txt").exists())
    if not scenes:
        sys.exit(f"No Middlebury scenes (im0.png + calib.txt) under {args.root}")
    rows = []
    for scene in scenes:
        for algo in ("bm", "sgbm"):
            for lr, wls in ((False, False), (True, False), (True, True)):
                r = evaluate(scene, algo, lr, wls)
                rows.append(r)
                print(f"{scene.name:24s} {algo:4s} lr={int(lr)} wls={int(wls)}  bad2 {100 * r['bad2']:5.1f}%  "
                      f"avgerr {r['avgerr']:5.2f}px  density {100 * r['density']:5.1f}%")
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "middlebury.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    # summary: mean over scenes per configuration
    lines = ["| Algorithm | LR check | WLS | bad-2.0 | Avg error (px) | Density |", "| --- | --- | --- | --- | --- | --- |"]
    keys = sorted({(r["algo"], r["lr_check"], r["wls"]) for r in rows})
    for k in keys:
        sub = [r for r in rows if (r["algo"], r["lr_check"], r["wls"]) == k]
        lines.append(f"| {k[0].upper()} | {'yes' if k[1] else 'no'} | {'yes' if k[2] else 'no'} | "
                     f"{100 * np.mean([r['bad2'] for r in sub]):.1f}% | {np.mean([r['avgerr'] for r in sub]):.2f} | "
                     f"{100 * np.mean([r['density'] for r in sub]):.0f}% |")
    (OUT / "middlebury.md").write_text(f"Mean over {len(scenes)} scenes.\n\n" + "\n".join(lines) + "\n")
    print(f"\nWrote {OUT / 'middlebury.csv'} and middlebury.md")


if __name__ == "__main__":
    main()
