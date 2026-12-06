// Shapes of the messages the engine sends (see batseye/server/app.py).

export type Algo = "bm" | "sgbm";
export type Mode = Algo | "compare";

export interface Reading {
  x: number | null;
  y: number | null;
  z: number | null;
  range: number | null;
  sigma: number | null;
  valid_frac: number;
  u: number;
  v: number;
  estimated?: boolean;
}

export type Readings = Partial<Record<Algo, Reading>> & { truth?: { z: number }; outside?: boolean };

export interface Timing {
  p50: number;
  p95: number;
  last: number;
}

export interface CalibCheck {
  name: string;
  value: number;
  unit: string;
  limit: number | null;
  pass: boolean;
  required?: boolean;
  detail?: string;
  grade?: string;
  rank?: number | null;
  tiers?: number[];
}

export interface GuidePose {
  key: string;
  n: number;
  title: string;
  state: "done" | "skipped" | "current" | "todo";
}

export interface CalibrationSummary {
  loaded: boolean;
  message?: string;
  path?: string;
  image_size?: [number, number];
  baseline_m?: number;
  f_px?: number;
  rms_left?: number;
  rms_right?: number;
  rms_stereo?: number;
  created?: string;
  source?: string;
  n_views?: number;
  checks?: CalibCheck[];
}

export interface CalibStatus {
  captures: number;
  auto: boolean;
  hint: string;
  ready: boolean;
  matched?: boolean;
  min_views?: number;
  solving?: boolean;
  guide?: {
    poses: GuidePose[];
    total: number;
    done: number;
    complete: boolean;
    current: null | { key: string; title: string; instruction: string; n: number };
  };
  left_sees?: boolean;
  right_sees?: boolean;
  left_corners: number;
  right_corners: number;
  common: number;
  board_corners: number;
  flash?: boolean;
  coverage: { grid: [number, number]; left: number[][]; right: number[][]; left_frac: number; right_frac: number };
  result: null | {
    ok: boolean;
    passed: boolean;
    grade: string;
    rank: number;
    pruned: number;
    error: string;
    checks: CalibCheck[];
    used_views: number;
    rejected_views: number;
    calibration: CalibrationSummary | null;
  };
}

export interface Health {
  status: "ok" | "misaligned" | "swapped" | "low_texture" | "unknown";
  message?: string;
  median_dy_px?: number;
  matches?: number;
}

export interface Geometry {
  proc_size: [number, number];
  f_px: number;
  baseline_m: number;
  cx: number;
  cy: number;
  num_disparities: number;
  min_depth_m: number;
  crop_x?: number;
  cx_depth?: number;
}

export interface ImageRef {
  name: string;
  offset: number;
  length: number;
  w: number;
  h: number;
}

export interface FrameHeader {
  type: "frame";
  index: number;
  mode: "depth" | "uncalibrated" | "calibration";
  latency_ms: number;
  skew_ms: number;
  fps: number;
  timings: Record<string, Timing>;
  valid: Partial<Record<Algo, number>>;
  gt: Partial<Record<Algo, { median_rel_err: number; bad_5pct: number; valid_frac: number }>>;
  health: Health;
  recording: boolean;
  geometry: Geometry | Record<string, never>;
  eval: { active: boolean; collected?: number; frames?: number };
  hover?: { x: number; y: number } & Readings;
  pins?: ({ id: number; x: number; y: number } & Readings)[];
  ms?: Partial<Record<Algo, number>>;
  calib?: CalibStatus;
  images: ImageRef[];
}

export interface CameraInfo {
  index: number;
  label: string;
  opened: boolean;
  backend: string;
  fps: number;
  error: string;
  width?: number;
  height?: number;
  fourcc?: string;
  brightness?: number;
  black?: boolean;
  name?: string;
}

export interface ProbedCamera {
  index: number;
  name?: string;
  virtual?: boolean;
  busy?: boolean;
  backend: string;
  width: number;
  height: number;
  brightness: number;
  black: boolean;
  thumb: string;
}

export interface SourceInfo {
  kind: "live" | "synthetic" | "replay" | "none";
  status: string;
  error?: string;
  cameras?: CameraInfo[];
  swap?: boolean;
  note?: string;
  name?: string;
  path?: string;
  targets?: { name: string; z: number }[];
}

export interface Recording {
  name: string;
  path: string;
  frames: number;
  fps: number;
  calibrated: boolean;
}

export interface Config {
  camera: {
    left_index: number;
    right_index: number;
    swap_lr: boolean;
    backend: string;
    width: number;
    height: number;
    fps: number;
    fourcc: string;
    autofocus: boolean;
    focus: number | null;
    exposure: number | null;
    gain: number | null;
    white_balance: number | null;
    max_skew_ms: number;
  };
  processing: {
    width: number;
    mode: Mode;
    near_limit_m: number;
    sigma_d_px: number;
    hover_window: number;
    health_interval_s: number;
    auto_swap: boolean;
  };
  bm: {
    block_size: number;
    pre_filter_cap: number;
    pre_filter_size: number;
    texture_threshold: number;
    uniqueness_ratio: number;
    speckle_window_size: number;
    speckle_range_px: number;
    disp12_max_diff: number;
  };
  sgbm: {
    block_size: number;
    pre_filter_cap: number;
    uniqueness_ratio: number;
    speckle_window_size: number;
    speckle_range_px: number;
    disp12_max_diff: number;
    p1_factor: number;
    p2_factor: number;
    mode: "sgbm" | "3way" | "hh" | "hh4";
  };
  filters: {
    lr_check: boolean;
    lr_tolerance_px: number;
    wls: boolean;
    wls_lambda: number;
    wls_sigma: number;
    wls_confidence: number;
    temporal: boolean;
    temporal_alpha: number;
    temporal_reset_px: number;
    temporal_hold_frames: number;
  };
  display: {
    z_min_m: number;
    z_max_m: number;
    colormap: "turbo" | "cividis" | "viridis" | "inferno";
    jpeg_quality: number;
    stereo_view_width: number;
  };
  board: { squares_x: number; squares_y: number; square_mm: number; marker_ratio: number; dictionary: string };
  calibration_path: string | null;
  preset: string;
}

export interface TrialAlgo {
  mean_m: number;
  error_pct: number;
  std_m: number;
  success_rate: number;
  measured_frac: number;
  ms_mean: number;
}

export interface Trial {
  trial_id: string;
  true_m: number;
  lighting: string;
  surface: string;
  note: string;
  timestamp: string;
  bm?: TrialAlgo;
  sgbm?: TrialAlgo;
}

export interface SpeedRow {
  algo: Algo;
  config: string;
  width: string;
  ms_mean: string;
  ms_p95: string;
  fps: string;
  measured_frac: string;
  timestamp: string;
}

export interface ChecklistItem {
  id: string;
  label: string;
  done: boolean;
  detail: string;
}

export interface AppState {
  type: "state";
  version: string;
  config: Config;
  presets: string[];
  source: SourceInfo;
  source_error: string;
  calibration: CalibrationSummary;
  geometry: Geometry | Record<string, never>;
  status: string;
  error: string;
  paused: boolean;
  recording: boolean;
  recordings: Recording[];
  colormap: string[];
  trials: Trial[];
  speed: SpeedRow[];
  figures: string[];
  checklist: ChecklistItem[];
  bench: { active: boolean; step?: number; steps?: number; label?: string };
  figures_busy: boolean;
  calibrating: boolean;
}

export interface Toast {
  id: number;
  level: "info" | "success" | "warning" | "error";
  message: string;
}

export interface Pin {
  id: number;
  x: number;
  y: number;
}

export type DeepPartial<T> = { [K in keyof T]?: T[K] extends object ? DeepPartial<T[K]> : T[K] };
