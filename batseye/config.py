"""Typed application settings, presets and persistence.

Every tunable value in BatsEye lives here. The dashboard edits settings by
sending JSON patches, which are deep-merged into the current config,
validated by Pydantic and saved to ``configs/user.yaml``.
"""
from __future__ import annotations

import copy
import math
import threading
from pathlib import Path
from typing import Any, Literal, Optional

import yaml
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "configs"
DATA_DIR = ROOT / "data"
CALIB_DIR = DATA_DIR / "calibrations"
RECORDINGS_DIR = DATA_DIR / "recordings"
SNAPSHOT_DIR = DATA_DIR / "snapshots"
EVAL_DIR = DATA_DIR / "eval"
USER_CONFIG = CONFIG_DIR / "user.yaml"


class CameraConfig(BaseModel):
    left_index: int = 0
    right_index: int = 1
    # Cameras are remembered by name (Windows renumbers them); occurrence tells
    # identical cameras apart (0 = first device with that name).
    left_name: Optional[str] = None
    left_occurrence: int = 0
    right_name: Optional[str] = None
    right_occurrence: int = 0
    swap_lr: bool = False
    backend: Literal["auto", "dshow", "msmf", "v4l2", "avfoundation", "any"] = "auto"
    width: int = 1280
    height: int = 720
    fps: int = 30
    fourcc: str = "MJPG"
    autofocus: bool = False
    focus: Optional[float] = None
    exposure: Optional[float] = None  # None = leave to the driver
    gain: Optional[float] = None
    white_balance: Optional[float] = None  # Kelvin; None = auto
    max_skew_ms: float = 16.0


class BMParams(BaseModel):
    block_size: int = Field(15, ge=5, le=51)
    pre_filter_cap: int = Field(31, ge=1, le=63)
    pre_filter_size: int = Field(9, ge=5, le=255)
    texture_threshold: int = Field(10, ge=0, le=100)
    uniqueness_ratio: int = Field(15, ge=0, le=100)
    speckle_window_size: int = Field(100, ge=0, le=500)
    speckle_range_px: float = Field(2.0, ge=0, le=16)
    disp12_max_diff: int = Field(1, ge=-1, le=16)


class SGBMParams(BaseModel):
    block_size: int = Field(5, ge=1, le=15)
    pre_filter_cap: int = Field(63, ge=1, le=63)
    uniqueness_ratio: int = Field(10, ge=0, le=100)
    speckle_window_size: int = Field(100, ge=0, le=500)
    speckle_range_px: float = Field(2.0, ge=0, le=16)
    disp12_max_diff: int = Field(1, ge=-1, le=16)
    p1_factor: int = Field(8, ge=1, le=64)
    p2_factor: int = Field(32, ge=2, le=256)
    mode: Literal["sgbm", "3way", "hh", "hh4"] = "3way"


class FilterConfig(BaseModel):
    lr_check: bool = True
    lr_tolerance_px: float = Field(1.0, ge=0.25, le=8)
    wls: bool = True
    wls_lambda: float = Field(8000.0, ge=100, le=50000)
    wls_sigma: float = Field(1.5, ge=0.1, le=5)
    wls_confidence: float = Field(0.5, ge=0.0, le=1.0)
    temporal: bool = True
    temporal_alpha: float = Field(0.4, ge=0.05, le=1.0)
    temporal_reset_px: float = Field(1.0, ge=0.1, le=16)
    temporal_hold_frames: int = Field(3, ge=0, le=30)
    # Readouts count a pixel as measured only within this distance (fraction of
    # width) of a real match; elsewhere the dense picture is an estimate.
    fill_radius_frac: float = Field(0.004, ge=0.0, le=0.1)
    # Pixels whose neighbourhood has less contrast than this (grey levels, std)
    # can't be matched reliably.
    texture_min: float = Field(3.0, ge=0.0, le=30.0)
    crop_unmatched: bool = True  # hide the left strip only the left camera sees


class ProcessingConfig(BaseModel):
    width: int = Field(640, ge=256, le=1920)
    mode: Literal["bm", "sgbm", "compare"] = "sgbm"
    near_limit_m: float = Field(0.4, ge=0.1, le=5.0)
    # Cap on the search range as a share of the image width. The left strip of
    # that width can't be matched, and a bigger range is slower.
    max_disparity_frac: float = Field(0.25, ge=0.1, le=0.5)
    sigma_d_px: float = Field(0.25, ge=0.01, le=4.0)
    hover_window: int = Field(9, ge=1, le=31)
    health_interval_s: float = Field(1.0, ge=0.2, le=30)
    auto_swap: bool = True


class DisplayConfig(BaseModel):
    z_min_m: float = Field(0.3, ge=0.05, le=20)
    z_max_m: float = Field(5.0, ge=0.2, le=50)
    colormap: Literal["turbo", "cividis", "viridis", "inferno"] = "turbo"
    jpeg_quality: int = Field(80, ge=30, le=100)
    stereo_view_width: int = Field(960, ge=320, le=2560)


class CalibrationBoardConfig(BaseModel):
    squares_x: int = 9
    squares_y: int = 6
    square_mm: float = 28.0  # replace with the caliper-measured value
    marker_ratio: float = 0.75
    dictionary: str = "DICT_5X5_100"


class AppConfig(BaseModel):
    camera: CameraConfig = CameraConfig()
    processing: ProcessingConfig = ProcessingConfig()
    bm: BMParams = BMParams()
    sgbm: SGBMParams = SGBMParams()
    filters: FilterConfig = FilterConfig()
    display: DisplayConfig = DisplayConfig()
    board: CalibrationBoardConfig = CalibrationBoardConfig()
    calibration_path: Optional[str] = None
    preset: str = "balanced"


PRESETS: dict[str, dict[str, Any]] = {
    "fast": {
        "processing": {"width": 480},
        "sgbm": {"mode": "3way", "block_size": 5},
        "bm": {"block_size": 15},
        "filters": {"lr_check": False, "wls": False, "temporal": True},
    },
    "balanced": {
        "processing": {"width": 640},
        "sgbm": {"mode": "3way", "block_size": 5, "uniqueness_ratio": 12},
        "bm": {"block_size": 15},
        "filters": {"lr_check": True, "wls": True, "temporal": True},
    },
    "quality": {
        "processing": {"width": 640},
        "sgbm": {"mode": "hh4", "block_size": 5},
        "bm": {"block_size": 19},
        "filters": {"lr_check": True, "wls": True, "temporal": True},
    },
}


def deep_merge(base: dict, patch: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def num_disparities_for(f_px: float, baseline_m: float, near_m: float, width: int, block: int,
                        max_frac: float = 0.5) -> int:
    """Smallest multiple of 16 that covers objects as close as ``near_m``,
    capped at ``max_frac`` of the image width."""
    d_max = f_px * baseline_m / max(near_m, 1e-3)
    nd = int(math.ceil(d_max / 16.0)) * 16
    limit = max(16, ((width - block - 2) // 16) * 16)
    cap = max(16, int(width * max_frac) // 16 * 16)
    return int(min(max(nd, 16), 320, limit, cap))


class ConfigStore:
    """Thread-safe holder of the live config with YAML persistence."""

    def __init__(self, path: Path = USER_CONFIG, persist: bool = True):
        self.path = path
        self.persist = persist
        self._lock = threading.Lock()
        self._cfg = AppConfig()
        self.version = 0
        if persist and path.exists():
            try:
                data = yaml.safe_load(path.read_text()) or {}
                self._cfg = AppConfig.model_validate(data)
            except Exception as exc:  # corrupt file: keep defaults, don't crash
                print(f"[config] ignoring {path}: {exc}")

    @property
    def cfg(self) -> AppConfig:
        with self._lock:
            return self._cfg

    def update(self, patch: dict) -> AppConfig:
        with self._lock:
            merged = deep_merge(self._cfg.model_dump(), patch)
            self._cfg = AppConfig.model_validate(merged)
            self.version += 1
            cfg = self._cfg
        self.save()
        return cfg

    def apply_preset(self, name: str) -> AppConfig:
        if name not in PRESETS:
            raise ValueError(f"unknown preset {name!r}")
        return self.update(deep_merge(PRESETS[name], {"preset": name}))

    def save(self) -> None:
        if not self.persist:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(yaml.safe_dump(self.cfg.model_dump(), sort_keys=False))
