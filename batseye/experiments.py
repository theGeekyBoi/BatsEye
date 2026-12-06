"""Experiments for the project report: accuracy/reliability trials, speed test,
figure capture, and the exportable report pack.

Everything is written under ``data/eval`` and ``data/figures`` so results
survive restarts, and ``build_report_zip`` packages them (CSV tables, charts,
figures, calibration summary and a markdown results file) in one download.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import platform
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Optional

import cv2
import numpy as np

from .config import DATA_DIR, EVAL_DIR, AppConfig
from .stereo.depth import disparity_to_depth
from .stereo.filters import WLS, TemporalFilter, raw_to_float, refine
from .stereo.matchers import build_matcher

if TYPE_CHECKING:
    from .pipeline import FrameResult, Pipeline

log = logging.getLogger("batseye.experiments")

ALGOS = ("bm", "sgbm")
TRIALS_CSV = EVAL_DIR / "trials.csv"
TRIAL_DIR = EVAL_DIR / "trials"
SPEED_CSV = EVAL_DIR / "speed.csv"
FIG_DIR = DATA_DIR / "figures"
SUCCESS_PCT = 5.0  # a frame "succeeds" when its estimate is within this % of the truth

LIGHTING = ("bright", "normal", "dim")
SURFACES = ("textured", "plain", "glossy")

TRIAL_FIELDS = [
    "trial_id", "timestamp", "true_m", "lighting", "surface", "note", "algo", "frames",
    "mean_m", "median_m", "std_m", "error_m", "error_pct", "abs_error_pct", "success_rate",
    "measured_frac", "ms_mean", "sigma_theory_m", "proc_width", "num_disparities", "baseline_mm",
    "preset", "lr_check", "wls", "temporal", "source",
]
SPEED_FIELDS = ["run_id", "timestamp", "algo", "config", "width", "frames", "ms_mean", "ms_p50", "ms_p95",
                "fps", "measured_frac", "num_disparities", "machine"]


# ------------------------------------------------------------------ trials
@dataclass
class TrialJob:
    true_m: float
    roi: tuple[float, float, float, float]  # normalised to the full left image
    frames: int
    lighting: str = ""
    surface: str = ""
    note: str = ""
    trial_id: str = field(default_factory=lambda: time.strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns() // 1000 % 1000000:06d}")
    samples: dict = field(default_factory=lambda: {a: [] for a in ALGOS})
    collected: int = 0


def roi_in_depth(roi, crop: int, full_w: int, h: int) -> Optional[tuple[int, int, int, int]]:
    """Full-image normalised ROI -> pixel box in the left-cropped depth map."""
    x0, y0, x1, y1 = roi
    wd = full_w - crop
    px0 = int(np.clip(x0 * full_w - crop, 0, wd))
    px1 = int(np.clip(x1 * full_w - crop, 0, wd))
    py0 = int(np.clip(y0 * h, 0, h))
    py1 = int(np.clip(y1 * h, 0, h))
    if px1 - px0 < 2 or py1 - py0 < 2:
        return None
    return px0, py0, px1, py1


def collect_trial_frame(job: TrialJob, outs: dict, crop: int, full_w: int):
    for algo, o in outs.items():
        box = roi_in_depth(job.roi, crop, full_w, o.depth.shape[0])
        if box is None:
            job.samples[algo].append((np.nan, 0.0, np.nan, o.ms))
            continue
        x0, y0, x1, y1 = box
        meas = o.depth[y0:y1, x0:x1]
        good = meas[~np.isnan(meas)]
        med = float(np.median(good)) if good.size else np.nan
        fill = o.depth_fill[y0:y1, x0:x1] if o.depth_fill is not None else meas
        fgood = fill[np.isfinite(fill)]
        fmed = float(np.median(fgood)) if fgood.size else np.nan
        job.samples[algo].append((med, good.size / max(meas.size, 1), fmed, o.ms))
    job.collected += 1


def finish_trial(job: TrialJob, cfg: AppConfig, res: "FrameResult", pipe: "Pipeline") -> list[dict]:
    g = res.geometry
    f, b = g.get("f_px", 0.0), g.get("baseline_m", 0.0)
    rows = []
    for algo, samples in job.samples.items():
        if not samples:
            continue
        arr = np.array(samples, np.float64)
        med, frac, fmed, ms = arr[:, 0], arr[:, 1], arr[:, 2], arr[:, 3]
        est = np.where(np.isfinite(med), med, fmed)  # measured if available, else the estimate
        good = est[np.isfinite(est)]
        mean = float(good.mean()) if good.size else float("nan")
        err = mean - job.true_m
        success = float((np.abs(good - job.true_m) / job.true_m * 100 <= SUCCESS_PCT).sum() / len(est))
        sig = job.true_m ** 2 * cfg.processing.sigma_d_px / (f * b) if f and b else float("nan")
        rows.append({
            "trial_id": job.trial_id, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "true_m": round(job.true_m, 4), "lighting": job.lighting, "surface": job.surface, "note": job.note,
            "algo": algo, "frames": len(samples),
            "mean_m": round(mean, 4), "median_m": round(float(np.median(good)), 4) if good.size else "",
            "std_m": round(float(good.std()), 5) if good.size else "",
            "error_m": round(err, 4), "error_pct": round(100 * err / job.true_m, 3),
            "abs_error_pct": round(abs(100 * err / job.true_m), 3),
            "success_rate": round(success, 4), "measured_frac": round(float(frac.mean()), 4),
            "ms_mean": round(float(ms.mean()), 2), "sigma_theory_m": round(sig, 5),
            "proc_width": cfg.processing.width, "num_disparities": g.get("num_disparities", ""),
            "baseline_mm": round(b * 1000, 1), "preset": cfg.preset,
            "lr_check": cfg.filters.lr_check, "wls": cfg.filters.wls, "temporal": cfg.filters.temporal,
            "source": pipe.source.kind if pipe.source else "",
        })
    _append_csv(TRIALS_CSV, TRIAL_FIELDS, rows)
    try:
        _save_trial_images(job, res, pipe.crop_x)
    except Exception:
        log.exception("saving trial images")
    return rows


def _save_trial_images(job: TrialJob, res: "FrameResult", crop: int):
    out = TRIAL_DIR / f"{job.trial_id}_{job.true_m:.2f}m"
    out.mkdir(parents=True, exist_ok=True)
    left = res.left.copy()
    H, W = left.shape[:2]
    x0, y0, x1, y1 = job.roi
    cv2.rectangle(left, (int(x0 * W), int(y0 * H)), (int(x1 * W), int(y1 * H)), (255, 200, 60), 2)
    cv2.imwrite(str(out / "left_roi.png"), left)
    for algo, o in res.algos.items():
        img = o.color.copy()
        box = roi_in_depth(job.roi, crop, W, img.shape[0])
        if box:
            cv2.rectangle(img, box[:2], box[2:], (255, 255, 255), 2)
        cv2.imwrite(str(out / f"depth_{algo}.png"), img)
    with (out / "samples.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["frame", "algo", "measured_median_m", "measured_frac", "estimate_median_m", "ms"])
        for algo, samples in job.samples.items():
            for i, s in enumerate(samples):
                w.writerow([i, algo, *[("" if not np.isfinite(v) else round(float(v), 5)) for v in s]])
    (out / "trial.json").write_text(json.dumps({
        "trial_id": job.trial_id, "true_m": job.true_m, "lighting": job.lighting, "surface": job.surface,
        "note": job.note, "roi_left_image": job.roi, "frames": job.frames}, indent=2))


def load_trials() -> list[dict]:
    if not TRIALS_CSV.exists():
        return []
    with TRIALS_CSV.open(newline="") as fh:
        return list(csv.DictReader(fh))


def archive_trials():
    if TRIALS_CSV.exists():
        TRIALS_CSV.rename(TRIALS_CSV.with_name(f"trials_{time.strftime('%Y%m%d-%H%M%S')}.csv"))


def delete_trial(trial_id: str) -> list[dict]:
    rows = [r for r in load_trials() if r.get("trial_id") != trial_id]
    TRIALS_CSV.parent.mkdir(parents=True, exist_ok=True)
    with TRIALS_CSV.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=TRIAL_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return rows


def summarize_trials(rows: list[dict]) -> list[dict]:
    """One entry per trial with both algorithms side by side (for the UI)."""
    by: dict[str, dict] = {}
    for r in rows:
        t = by.setdefault(r["trial_id"], {"trial_id": r["trial_id"], "true_m": _f(r["true_m"]),
                                          "lighting": r.get("lighting", ""), "surface": r.get("surface", ""),
                                          "note": r.get("note", ""), "timestamp": r.get("timestamp", "")})
        t[r["algo"]] = {k: _f(r.get(k)) for k in ("mean_m", "error_pct", "std_m", "success_rate",
                                                   "measured_frac", "ms_mean")}
    return sorted(by.values(), key=lambda t: t["timestamp"])


# -------------------------------------------------------------- speed test
BENCH_CONFIGS = [
    ("raw", dict(lr_check=False, wls=False, temporal=False)),
    ("+ LR check", dict(lr_check=True, wls=False, temporal=False)),
    ("+ WLS", dict(lr_check=True, wls=True, temporal=False)),
    ("full (+ temporal)", dict(lr_check=True, wls=True, temporal=True)),
]


@dataclass
class BenchJob:
    frames_per: int = 20
    warmup: int = 3
    step: int = 0
    seen: int = 0
    run_id: str = field(default_factory=lambda: time.strftime("%Y%m%d-%H%M%S"))
    times: list = field(default_factory=list)
    valid: list = field(default_factory=list)
    rows: list = field(default_factory=list)
    _built: Optional[tuple] = None

    @property
    def plan(self):
        return [(a, name, flt) for a in ALGOS for name, flt in BENCH_CONFIGS]

    @property
    def steps(self) -> int:
        return len(self.plan)

    @property
    def label(self) -> str:
        if self.step >= self.steps:
            return "done"
        a, name, _ = self.plan[self.step]
        return f"{a.upper()} {name}"


def bench_step(pipe: "Pipeline", pair, cfg: AppConfig) -> Optional[list[dict]]:
    """Time one frame of the current configuration; returns all rows when done."""
    j = pipe.bench_job
    r = pipe.rectifier
    L, R = r.rectify(pair.left, pair.right)
    gl = cv2.cvtColor(L, cv2.COLOR_BGR2GRAY)
    gr = cv2.cvtColor(R, cv2.COLOR_BGR2GRAY)
    algo, name, flt = j.plan[j.step]
    fc = cfg.filters.model_copy(update=flt)
    nd = pipe.num_disparities
    if j._built is None or j._built[0] != j.step:
        m = build_matcher(algo, cfg, nd)
        j._built = (j.step, m, WLS(m.left, fc.wls_lambda, fc.wls_sigma) if fc.wls else None, TemporalFilter())
    _, m, wls, tf = j._built
    t0 = time.perf_counter()
    raw_l, raw_r = m.compute(gl, gr, with_right=fc.lr_check or fc.wls)
    if fc.lr_check or fc.wls:
        show, support = refine(raw_l, raw_r, gl, fc, nd, wls)
    else:
        show = raw_to_float(raw_l)
        support = ~np.isnan(show)
    if fc.temporal:
        show = tf(show, fc.temporal_alpha, fc.temporal_reset_px, fc.temporal_hold_frames)
    pipe.colormapper(show, r.f, r.baseline, cfg.display.z_min_m, cfg.display.z_max_m, cfg.display.colormap)
    ms = (time.perf_counter() - t0) * 1000.0
    j.seen += 1
    if j.seen > j.warmup:
        j.times.append(ms)
        j.valid.append(float(support[:, nd:].mean()))
    if len(j.times) >= j.frames_per:
        t = np.array(j.times)
        j.rows.append({
            "run_id": j.run_id, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"), "algo": algo, "config": name,
            "width": r.size[0], "frames": len(t), "ms_mean": round(float(t.mean()), 2),
            "ms_p50": round(float(np.median(t)), 2), "ms_p95": round(float(np.percentile(t, 95)), 2),
            "fps": round(1000.0 / float(t.mean()), 1), "measured_frac": round(float(np.mean(j.valid)), 4),
            "num_disparities": nd, "machine": f"{platform.system()} {platform.machine()} {platform.processor()}".strip(),
        })
        j.step += 1
        j.seen, j.times, j.valid, j._built = 0, [], [], None
        if j.step >= j.steps:
            _append_csv(SPEED_CSV, SPEED_FIELDS, j.rows)
            return j.rows
    return None


def load_speed() -> list[dict]:
    if not SPEED_CSV.exists():
        return []
    with SPEED_CSV.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        return []
    last = rows[-1]["run_id"]
    return [r for r in rows if r["run_id"] == last]


# ----------------------------------------------------------------- figures
def capture_figures(pipe: "Pipeline", pair, L, R, gl, gr, outs: dict, cfg: AppConfig):
    """Save every image the report needs from one moment of the live feed."""
    try:
        out = FIG_DIR / time.strftime("%Y%m%d-%H%M%S")
        out.mkdir(parents=True, exist_ok=True)
        r = pipe.rectifier
        crop = pipe.crop_x
        cv2.imwrite(str(out / "01_left_raw.png"), pair.left)
        cv2.imwrite(str(out / "02_right_raw.png"), pair.right)
        cv2.imwrite(str(out / "03_rectified_pair.png"), _with_lines(np.hstack([L, R])))
        nd = pipe.num_disparities
        stages: dict[str, list] = {}
        for algo in ALGOS:
            m = build_matcher(algo, cfg, nd)
            fc = cfg.filters
            raw_l, raw_r = m.compute(gl, gr, with_right=True)
            raw = raw_to_float(raw_l)
            lr_fc = fc.model_copy(update={"wls": False})
            lr, _ = refine(raw_l, raw_r, gl, lr_fc.model_copy(update={"lr_check": True}), nd, None)
            wls, _ = refine(raw_l, raw_r, gl, fc, nd, WLS(m.left, fc.wls_lambda, fc.wls_sigma))
            final = outs[algo].depth_fill if algo in outs and outs[algo].depth_fill is not None else None
            imgs = []
            for i, (name, d) in enumerate((("raw", raw), ("lr_check", lr), ("wls", wls))):
                d = d[:, crop:] if crop else d
                img = pipe.colormapper(np.ascontiguousarray(d), r.f, r.baseline, cfg.display.z_min_m,
                                       cfg.display.z_max_m, cfg.display.colormap)
                cv2.imwrite(str(out / f"04_{algo}_{i + 1}_{name}.png"), img)
                imgs.append((name, img, disparity_to_depth(np.ascontiguousarray(d), r.f, r.baseline)))
            if final is not None:
                cv2.imwrite(str(out / f"04_{algo}_4_final.png"), outs[algo].color)
                imgs.append(("final (+ temporal)", outs[algo].color, final))
            stages[algo] = imgs
        left_c = L[:, crop:] if crop else L
        cv2.imwrite(str(out / "05_left_rectified_cropped.png"), left_c)
        _montages(out, left_c, R, stages, cfg)
        (out / "info.json").write_text(json.dumps({"geometry": pipe.geometry(), "config": cfg.model_dump()},
                                                  indent=2, default=str))
        pipe.emit("figures_done", {"path": str(out), "name": out.name})
        pipe.emit("toast", {"level": "success", "message": f"Figure set saved to data/figures/{out.name}"})
    except Exception as exc:
        log.exception("figure capture")
        pipe.emit("toast", {"level": "error", "message": f"Figure capture failed: {exc}"})
    finally:
        pipe.figures_busy = False


def _with_lines(img: np.ndarray, n: int = 12) -> np.ndarray:
    img = img.copy()
    h, w = img.shape[:2]
    for i in range(1, n):
        y = int(i * h / n)
        cv2.line(img, (0, y), (w, y), (60, 220, 60), 1, cv2.LINE_AA)
    cv2.line(img, (w // 2, 0), (w // 2, h), (20, 20, 20), 2)
    return img


def list_figures() -> list[str]:
    if not FIG_DIR.exists():
        return []
    return sorted((p.name for p in FIG_DIR.iterdir() if p.is_dir()), reverse=True)


# -------------------------------------------------------------- charts
BM_C, SGBM_C = "#f47230", "#257de0"  # categorical slots: orange, blue
STYLE = {"bm": dict(color=BM_C, marker="s", label="BM"), "sgbm": dict(color=SGBM_C, marker="o", label="SGBM")}


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "font.family": "serif", "font.size": 9, "axes.titlesize": 9, "axes.labelsize": 9,
        "legend.fontsize": 8, "xtick.labelsize": 8, "ytick.labelsize": 8, "axes.spines.top": False,
        "axes.spines.right": False, "axes.grid": True, "grid.color": "#e6e6e6", "grid.linewidth": 0.6,
        "axes.edgecolor": "#888888", "savefig.dpi": 300, "savefig.bbox": "tight", "figure.dpi": 100,
    })
    return plt


def _montages(out: Path, left, right, stages: dict, cfg: AppConfig):
    plt = _plt()
    rgb = lambda im: cv2.cvtColor(im, cv2.COLOR_BGR2RGB)  # noqa: E731
    # depth comparison: left | BM | SGBM
    fig, ax = plt.subplots(1, 3, figsize=(7.16, 1.75))
    panels = [("(a) Left image (rectified)", left)] + [
        (f"({c}) {a.upper()} depth", stages[a][-1][1]) for c, a in zip("bc", ALGOS) if a in stages]
    for axi, (t, im) in zip(ax, panels):
        axi.imshow(rgb(im))
        axi.set_title(t)
        axi.axis("off")
    fig.savefig(out / "fig_depth_comparison.png")
    plt.close(fig)
    # filter stages: 2 rows x 4
    n = max(len(v) for v in stages.values())
    fig, ax = plt.subplots(len(stages), n, figsize=(7.16, 0.95 * len(stages) + 0.4), squeeze=False)
    for i, (algo, imgs) in enumerate(stages.items()):
        for k in range(n):
            a = ax[i][k]
            a.axis("off")
            if k < len(imgs):
                a.imshow(rgb(imgs[k][1]))
                if i == 0:
                    a.set_title(imgs[k][0])
        ax[i][0].text(-0.06, 0.5, algo.upper(), transform=ax[i][0].transAxes, rotation=90, va="center",
                      ha="right", fontsize=9)
    fig.savefig(out / "fig_filter_stages.png")
    plt.close(fig)


def _f(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return float("nan")


def make_charts(rows: list[dict], speed: list[dict], out: Path) -> list[str]:
    """Report charts as PNG (300 dpi, sized for an IEEE column). Returns file names."""
    plt = _plt()
    made = []
    W1 = 3.5  # IEEE single column, inches
    acc = [r for r in rows if r.get("lighting", "normal") in ("normal", "") and r.get("surface", "textured")
           in ("textured", "")]
    acc = acc or rows
    if acc:
        # 1. estimated vs true
        fig, ax = plt.subplots(figsize=(W1, 2.6))
        mx = max(_f(r["true_m"]) for r in acc) * 1.1
        ax.plot([0, mx], [0, mx], color="#999999", lw=1, ls="--", label="ideal")
        for algo in ALGOS:
            rs = [r for r in acc if r["algo"] == algo]
            if rs:
                ax.errorbar([_f(r["true_m"]) for r in rs], [_f(r["mean_m"]) for r in rs],
                            yerr=[_f(r["std_m"]) for r in rs], ls="none", ms=5, capsize=2, lw=1, **STYLE[algo])
        ax.set_xlabel("True distance (m)")
        ax.set_ylabel("Estimated distance (m)")
        ax.set_xlim(0, mx)
        ax.set_ylim(0, mx)
        ax.legend(frameon=False)
        fig.savefig(out / "chart_accuracy.png")
        plt.close(fig)
        made.append("chart_accuracy.png")
        # 2. absolute error vs distance, with the theoretical 1-sigma curve
        fig, ax = plt.subplots(figsize=(W1, 2.4))
        for algo in ALGOS:
            rs = sorted([r for r in acc if r["algo"] == algo], key=lambda r: _f(r["true_m"]))
            if rs:
                ax.plot([_f(r["true_m"]) for r in rs], [_f(r["abs_error_pct"]) for r in rs], lw=1.5, ms=5,
                        **STYLE[algo])
        th = sorted({(_f(r["true_m"]), _f(r["sigma_theory_m"])) for r in acc if np.isfinite(_f(r["sigma_theory_m"]))})
        if th:
            ax.plot([t[0] for t in th], [100 * t[1] / t[0] for t in th], color="#666666", lw=1, ls=":",
                    label="theory (1σ, 0.25 px)")
        ax.set_xlabel("True distance (m)")
        ax.set_ylabel("Absolute error (%)")
        ax.set_ylim(bottom=0)
        ax.legend(frameon=False)
        fig.savefig(out / "chart_error_vs_distance.png")
        plt.close(fig)
        made.append("chart_error_vs_distance.png")
        # 3. temporal noise vs distance
        fig, ax = plt.subplots(figsize=(W1, 2.2))
        for algo in ALGOS:
            rs = sorted([r for r in acc if r["algo"] == algo], key=lambda r: _f(r["true_m"]))
            if rs:
                ax.plot([_f(r["true_m"]) for r in rs], [1000 * _f(r["std_m"]) for r in rs], lw=1.5, ms=5,
                        **STYLE[algo])
        ax.set_xlabel("True distance (m)")
        ax.set_ylabel("Frame-to-frame std (mm)")
        ax.set_ylim(bottom=0)
        ax.legend(frameon=False)
        fig.savefig(out / "chart_noise_vs_distance.png")
        plt.close(fig)
        made.append("chart_noise_vs_distance.png")
    # 4. reliability by condition
    cond = _condition_table(rows)
    if cond:
        short = {"baseline (normal light, textured)": "baseline", "bright light": "bright", "dim light": "dim",
                 "plain surface": "plain", "glossy surface": "glossy", "textured surface": "textured"}
        labels = [short.get(c["condition"], c["condition"]) for c in cond]
        x = np.arange(len(labels))
        fig, axes = plt.subplots(1, 2, figsize=(7.16, 2.3))
        for ax, key, ylab in ((axes[0], "success_rate", "Frames within 5% (%)"),
                              (axes[1], "measured_frac", "Target pixels measured (%)")):
            for k, algo in enumerate(ALGOS):
                vals = [100 * c[algo][key] if c.get(algo) else 0 for c in cond]
                ax.bar(x + (k - 0.5) * 0.38, vals, width=0.36, color=STYLE[algo]["color"], label=STYLE[algo]["label"],
                       edgecolor="white", linewidth=0.8, hatch="" if algo == "sgbm" else "///")
            ax.set_xticks(x)
            ax.set_xticklabels(labels)
            ax.set_xlabel("Condition")
            ax.set_ylabel(ylab)
            ax.set_ylim(0, 105)
            ax.grid(axis="x", visible=False)
        h, lab = axes[0].get_legend_handles_labels()
        fig.legend(h, lab, frameon=False, loc="upper center", ncol=2, bbox_to_anchor=(0.5, 1.06))
        fig.savefig(out / "chart_reliability.png")
        plt.close(fig)
        made.append("chart_reliability.png")
    # 5. speed
    if speed:
        cfgs = [c for c, _ in BENCH_CONFIGS]
        x = np.arange(len(cfgs))
        fig, ax = plt.subplots(figsize=(W1, 2.4))
        for k, algo in enumerate(ALGOS):
            vals = [next((_f(r["ms_mean"]) for r in speed if r["algo"] == algo and r["config"] == c), 0) for c in cfgs]
            bars = ax.bar(x + (k - 0.5) * 0.38, vals, width=0.36, color=STYLE[algo]["color"], label=STYLE[algo]["label"],
                          edgecolor="white", linewidth=0.8, hatch="" if algo == "sgbm" else "///")
            for b_, v in zip(bars, vals):
                ax.text(b_.get_x() + b_.get_width() / 2, v, f"{v:.0f}", ha="center", va="bottom", fontsize=7)
        ax.set_xticks(x)
        ax.set_xticklabels(["raw", "+ LR\ncheck", "+ WLS", "+ temporal\n(full)"])
        ax.set_ylabel("Time per frame (ms)")
        ax.grid(axis="x", visible=False)
        ax.legend(frameon=False)
        fig.savefig(out / "chart_speed.png")
        plt.close(fig)
        made.append("chart_speed.png")
    return made


def _condition_table(rows: list[dict]) -> list[dict]:
    """Group trials by lighting / surface; averages per algorithm."""
    groups: dict[str, dict] = {}
    for r in rows:
        light, surf = r.get("lighting") or "normal", r.get("surface") or "textured"
        keys = []
        if surf == "textured":
            keys.append(f"{light} light")
        if light == "normal":
            keys.append(f"{surf} surface")
        for key in keys:
            g = groups.setdefault(key, {a: [] for a in ALGOS})
            if r["algo"] in g:
                g[r["algo"]].append(r)
    order = ["normal light", "bright light", "dim light"] + [f"{s} surface" for s in SURFACES]
    out = []
    for key in sorted(groups, key=lambda k: order.index(k) if k in order else 99):
        if key == "textured surface":
            continue  # same trials as "normal light"
        entry = {"condition": "baseline (normal light, textured)" if key == "normal light" else key}
        for algo, rs in groups[key].items():
            if rs:
                entry[algo] = {
                    "n": len(rs),
                    "abs_error_pct": float(np.nanmean([_f(r["abs_error_pct"]) for r in rs])),
                    "std_m": float(np.nanmean([_f(r["std_m"]) for r in rs])),
                    "success_rate": float(np.nanmean([_f(r["success_rate"]) for r in rs])),
                    "measured_frac": float(np.nanmean([_f(r["measured_frac"]) for r in rs])),
                }
        out.append(entry)
    return out


# --------------------------------------------------------- checklist/report
def checklist(rows: list[dict], speed: list[dict], figures: list[str], calib: dict) -> list[dict]:
    t = summarize_trials(rows)
    acc = {round(x["true_m"], 2) for x in t if x["lighting"] in ("normal", "") and x["surface"] in ("textured", "")}
    lights = {x["lighting"] for x in t if x["surface"] in ("textured", "")}
    surfs = {x["surface"] for x in t if x["lighting"] in ("normal", "")}
    return [
        {"id": "calib", "label": "Calibration saved", "done": bool(calib.get("loaded")),
         "detail": (f"RMS {calib.get('rms_stereo', 0):.2f} px · baseline {1000 * calib.get('baseline_m', 0):.0f} mm"
                    if calib.get("loaded") else "Run the calibration wizard")},
        {"id": "accuracy", "label": "Accuracy: 5+ distances (normal light, textured)", "done": len(acc) >= 5,
         "detail": f"{len(acc)} of 5 · " + (", ".join(f"{d:g} m" for d in sorted(acc)) or "none yet")},
        {"id": "lighting", "label": "Lighting: bright, normal, dim (textured target)",
         "done": set(LIGHTING) <= lights, "detail": ", ".join(x for x in LIGHTING if x in lights) or "none yet"},
        {"id": "surface", "label": "Surfaces: textured, plain, glossy (normal light)",
         "done": set(SURFACES) <= surfs, "detail": ", ".join(x for x in SURFACES if x in surfs) or "none yet"},
        {"id": "speed", "label": "Speed test run", "done": bool(speed),
         "detail": f"{speed[0]['timestamp'][:16].replace('T', ' ')}" if speed else "Run it once on the laptop"},
        {"id": "figures", "label": "Figure set captured", "done": bool(figures),
         "detail": f"{len(figures)} set(s)" if figures else "Capture one with a good scene in view"},
    ]


def results_markdown(rows: list[dict], speed: list[dict], calib: dict) -> str:
    L = ["# BatsEye results", "", f"Generated {time.strftime('%Y-%m-%d %H:%M')}.", ""]
    if calib.get("loaded"):
        L += ["## Calibration", "",
              "| Quantity | Value |", "| --- | --- |",
              f"| Image size | {calib.get('image_size')} |",
              f"| Stereo RMS reprojection error | {calib.get('rms_stereo', float('nan')):.3f} px |",
              f"| Baseline | {1000 * calib.get('baseline_m', float('nan')):.1f} mm |",
              f"| Focal length | {calib.get('f_px', float('nan')):.1f} px |",
              f"| Views used | {calib.get('n_views', '')} |", ""]
    t = summarize_trials(rows)
    if t:
        L += ["## Accuracy and reliability trials", "",
              "| Distance (m) | Lighting | Surface | BM mean (m) | BM error | BM std (mm) | BM success | "
              "SGBM mean (m) | SGBM error | SGBM std (mm) | SGBM success |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for x in sorted(t, key=lambda x: (x["lighting"], x["surface"], x["true_m"])):
            cells = [f"{x['true_m']:.2f}", x["lighting"] or "normal", x["surface"] or "textured"]
            for a in ALGOS:
                v = x.get(a)
                cells += ([f"{v['mean_m']:.3f}", f"{v['error_pct']:+.1f}%", f"{1000 * v['std_m']:.1f}",
                           f"{100 * v['success_rate']:.0f}%"] if v else ["", "", "", ""])
            L.append("| " + " | ".join(cells) + " |")
        L.append("")
        cond = _condition_table(rows)
        if cond:
            L += ["## Reliability by condition (averaged over trials)", "",
                  "| Condition | BM abs error | BM success | BM measured | SGBM abs error | SGBM success | SGBM measured |",
                  "| --- | --- | --- | --- | --- | --- | --- |"]
            for c in cond:
                cells = [c["condition"]]
                for a in ALGOS:
                    v = c.get(a)
                    cells += ([f"{v['abs_error_pct']:.1f}%", f"{100 * v['success_rate']:.0f}%",
                               f"{100 * v['measured_frac']:.0f}%"] if v else ["", "", ""])
                L.append("| " + " | ".join(cells) + " |")
            L.append("")
    if speed:
        L += ["## Speed (time per frame, matching + filtering + colouring)", "",
              f"Machine: {speed[0].get('machine', '')} · width {speed[0]['width']} px · "
              f"{speed[0]['num_disparities']} disparities", "",
              "| Algorithm | Configuration | Mean (ms) | p95 (ms) | Equivalent fps | Measured pixels |",
              "| --- | --- | --- | --- | --- | --- |"]
        for r in speed:
            L.append(f"| {r['algo'].upper()} | {r['config']} | {_f(r['ms_mean']):.1f} | {_f(r['ms_p95']):.1f} | "
                     f"{_f(r['fps']):.1f} | {100 * _f(r['measured_frac']):.0f}% |")
        L.append("")
    L += ["## Definitions", "",
          "- **Error**: mean estimate minus tape-measured distance, as % of the distance.",
          "- **Std**: standard deviation of the per-frame median depth over the trial (temporal noise).",
          f"- **Success**: share of frames whose estimate is within {SUCCESS_PCT:g}% of the true distance.",
          "- **Measured**: share of target pixels backed by a left-right consistent match on texture "
          "(the rest of the picture is filled by the WLS filter and counts as an estimate).",
          "- **Theory**: depth uncertainty ΔZ = Z²·σd / (f·B) with σd = 0.25 px.", ""]
    return "\n".join(L)


def build_report_zip(calib: dict, calib_path: Optional[str]) -> bytes:
    rows = load_trials()
    speed = load_speed()
    buf = io.BytesIO()
    import tempfile
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        tmpd = Path(tmp)
        charts = make_charts(rows, speed, tmpd)
        for c in charts:
            z.write(tmpd / c, f"charts/{c}")
        z.writestr("results.md", results_markdown(rows, speed, calib))
        if TRIALS_CSV.exists():
            z.write(TRIALS_CSV, "data/trials.csv")
        if SPEED_CSV.exists():
            z.write(SPEED_CSV, "data/speed.csv")
        if TRIAL_DIR.exists():
            for p in TRIAL_DIR.rglob("*"):
                if p.is_file():
                    z.write(p, f"data/trials/{p.relative_to(TRIAL_DIR)}")
        figs = list_figures()
        if figs:
            latest = FIG_DIR / figs[0]
            for p in latest.iterdir():
                if p.is_file():
                    z.write(p, f"figures/{p.name}")
        z.writestr("calibration_summary.json", json.dumps(calib, indent=2, default=str))
        if calib_path and Path(calib_path).exists():
            z.write(calib_path, "calibration.yaml")
    return buf.getvalue()


def _append_csv(path: Path, fields: list[str], rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerows(rows)


def depth_in_strip(x: float, geometry: dict) -> bool:
    w = (geometry.get("proc_size") or [0])[0]
    return bool(w) and x * w < geometry.get("crop_x", 0)
