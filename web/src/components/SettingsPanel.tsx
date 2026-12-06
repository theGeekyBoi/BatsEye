import { ArrowLeftRight, Lock, LockOpen, SlidersHorizontal, Unlock, Video, X } from "lucide-react";
import type { AppState, Config, DeepPartial } from "../lib/types";
import { clsx, fmtM } from "../lib/format";
import { Group, Select, Slider, Switch, Tip } from "./ui";

interface Props {
  state: AppState;
  patch: (p: DeepPartial<Config>) => void;
  send: (m: Record<string, unknown>) => void;
  overlayOpacity: number;
  setOverlayOpacity: (v: number) => void;
  onChooseCameras: () => void;
  onClose: () => void;
  embedded?: boolean;
}

const RESOLUTIONS = [
  { value: "640x480", label: "640 × 480" },
  { value: "1280x720", label: "1280 × 720" },
  { value: "1920x1080", label: "1920 × 1080" },
];

export function SettingsPanel({ state, patch, send, overlayOpacity, setOverlayOpacity, onChooseCameras, onClose, embedded }: Props) {
  const c = state.config;
  const g = state.geometry && "f_px" in state.geometry ? state.geometry : null;
  const mode = c.processing.mode;
  const live = state.source.kind === "live";
  const showBM = mode !== "sgbm";
  const showSGBM = mode !== "bm";
  const exposureLocked = c.camera.exposure != null;

  return (
    <aside className={embedded ? "flex min-h-0 flex-1 flex-col" : "panel flex min-h-0 w-[300px] shrink-0 flex-col overflow-hidden"}>
      {!embedded && (
        <div className="flex h-11 shrink-0 items-center gap-2 border-b border-line px-4">
          <SlidersHorizontal size={14} className="text-muted" />
          <span className="text-[13px] font-semibold">Settings</span>
          <button className="btn btn-ghost btn-icon ml-auto h-7" onClick={onClose} title="Hide settings (,)"><X size={14} /></button>
        </div>
      )}
      <div className="min-h-0 flex-1 overflow-y-auto">
        <Group title="Cameras" defaultOpen={live}>
          <button className="btn btn-primary w-full justify-center" onClick={onChooseCameras}>
            <Video size={14} /> Choose cameras
          </button>
          <div className="grid grid-cols-2 gap-2">
            <label className="space-y-1.5">
              <span className="text-[12px] text-muted">Left index</span>
              <Select value={c.camera.left_index} options={[0, 1, 2, 3, 4, 5].map((i) => ({ value: i, label: `Camera ${i}` }))}
                onChange={(v) => patch({ camera: { left_index: v } })} />
            </label>
            <label className="space-y-1.5">
              <span className="text-[12px] text-muted">Right index</span>
              <Select value={c.camera.right_index} options={[0, 1, 2, 3, 4, 5].map((i) => ({ value: i, label: `Camera ${i}` }))}
                onChange={(v) => patch({ camera: { right_index: v } })} />
            </label>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <label className="space-y-1.5">
              <span className="text-[12px] text-muted">Resolution</span>
              <Select
                value={`${c.camera.width}x${c.camera.height}`}
                options={RESOLUTIONS}
                onChange={(v) => {
                  const [w, h] = String(v).split("x").map(Number);
                  patch({ camera: { width: w, height: h } });
                }}
              />
            </label>
            <label className="space-y-1.5">
              <span className="text-[12px] text-muted">Backend</span>
              <Select value={c.camera.backend}
                options={[{ value: "auto", label: "Auto" }, { value: "dshow", label: "DirectShow" }, { value: "msmf", label: "Media Foundation" }, { value: "any", label: "Any" }]}
                onChange={(v) => patch({ camera: { backend: v } })} />
            </label>
          </div>
          <div className="grid grid-cols-2 gap-1.5">
            <button className="btn justify-center" disabled={!live} onClick={() => send({ type: "camera", action: "swap" })}>
              <ArrowLeftRight size={14} /> Swap L/R
            </button>
            {exposureLocked ? (
              <button className="btn justify-center" disabled={!live} onClick={() => send({ type: "camera", action: "unlock" })}>
                <Unlock size={14} /> Unlock
              </button>
            ) : (
              <Tip content="Copies the left camera's current exposure, gain, focus and white balance to both cameras and stops them changing.">
                <button className="btn justify-center" disabled={!live} onClick={() => send({ type: "camera", action: "lock" })}>
                  <Lock size={14} /> Lock exposure
                </button>
              </Tip>
            )}
            <button className="btn justify-center" disabled={!live} onClick={() => send({ type: "camera", action: "driver_dialog", which: "left" })}>
              Driver: left
            </button>
            <button className="btn justify-center" disabled={!live} onClick={() => send({ type: "camera", action: "driver_dialog", which: "right" })}>
              Driver: right
            </button>
          </div>
          <Switch label="Autofocus" checked={c.camera.autofocus}
            tip="Keep off: refocusing changes the lens geometry and invalidates calibration."
            onChange={(v) => patch({ camera: { autofocus: v } })} />
          <div className="flex items-center gap-1.5 text-[11.5px] text-dim">
            {exposureLocked ? <Lock size={12} /> : <LockOpen size={12} />}
            {exposureLocked ? "Exposure locked on both cameras" : "Exposure on auto"}
          </div>
        </Group>
        <Group title="Presets">
          <div className="grid grid-cols-3 gap-1.5">
            {state.presets.map((p) => (
              <button
                key={p}
                onClick={() => send({ type: "preset", name: p })}
                className={clsx("btn h-8 justify-center px-0 capitalize", c.preset === p && "border-accent/60 bg-accent/10 text-accent")}
              >
                {p}
              </button>
            ))}
          </div>
          <p className="text-[11.5px] leading-snug text-dim">
            Balanced (default) checks matches both ways and smooths with WLS. Fast drops to 480 px and skips both. Quality uses the slower 8-direction SGBM.
          </p>
        </Group>

        <Group title="Range">
          <Slider
            label="Nearest distance" value={c.processing.near_limit_m} min={0.2} max={2} step={0.05}
            format={(v) => `${v.toFixed(2)} m`}
            tip="Sets the disparity search range. Closer = more disparities to search = slower."
            onChange={(v) => patch({ processing: { near_limit_m: v } })}
          />
          {g && (
            <div className="num flex justify-between text-[11px] text-dim">
              <span>{g.num_disparities} disparities</span>
              <span>sees from {fmtM(g.min_depth_m)}</span>
            </div>
          )}
          <div className="space-y-1.5">
            <span className="text-[12px] text-muted">Processing width</span>
            <Select
              value={c.processing.width}
              options={[480, 640, 800, 960].map((w) => ({ value: w, label: `${w} px` }))}
              onChange={(v) => patch({ processing: { width: v } })}
            />
          </div>
        </Group>

        {showSGBM && (
          <Group title="SGBM matcher">
            <Slider label="Block size" value={c.sgbm.block_size} min={1} max={11} step={2}
              tip="Matching window (odd). Larger = smoother, fewer holes, blurrier edges."
              onChange={(v) => patch({ sgbm: { block_size: v } })} />
            <Slider label="Uniqueness" value={c.sgbm.uniqueness_ratio} min={0} max={30}
              format={(v) => `${v}%`}
              tip="How much better the best match must be than the second best. Higher rejects ambiguous pixels."
              onChange={(v) => patch({ sgbm: { uniqueness_ratio: v } })} />
            <Slider label="Smoothness P1" value={c.sgbm.p1_factor} min={1} max={32}
              tip="Penalty for small disparity changes between neighbours (x block size²)."
              onChange={(v) => patch({ sgbm: { p1_factor: v } })} />
            <Slider label="Smoothness P2" value={c.sgbm.p2_factor} min={4} max={128}
              tip="Penalty for large jumps. Must exceed P1. Higher = flatter surfaces."
              onChange={(v) => patch({ sgbm: { p2_factor: Math.max(v, c.sgbm.p1_factor + 1) } })} />
            <div className="space-y-1.5">
              <span className="text-[12px] text-muted">Mode</span>
              <Select
                value={c.sgbm.mode}
                options={[
                  { value: "3way", label: "3-way (fastest)" },
                  { value: "sgbm", label: "5-direction" },
                  { value: "hh4", label: "8-direction HH4" },
                  { value: "hh", label: "8-direction full (slow)" },
                ]}
                onChange={(v) => patch({ sgbm: { mode: v } })}
              />
            </div>
          </Group>
        )}

        {showBM && (
          <Group title="BM matcher">
            <Slider label="Block size" value={c.bm.block_size} min={5} max={41} step={2}
              tip="Matching window (odd). BM needs larger windows than SGBM."
              onChange={(v) => patch({ bm: { block_size: v } })} />
            <Slider label="Texture threshold" value={c.bm.texture_threshold} min={0} max={60}
              tip="Rejects windows with too little texture to match reliably."
              onChange={(v) => patch({ bm: { texture_threshold: v } })} />
            <Slider label="Uniqueness" value={c.bm.uniqueness_ratio} min={0} max={40} format={(v) => `${v}%`}
              onChange={(v) => patch({ bm: { uniqueness_ratio: v } })} />
            <Slider label="Pre-filter cap" value={c.bm.pre_filter_cap} min={1} max={63}
              tip="Clips the Sobel pre-filter response. Lower is more robust to brightness differences."
              onChange={(v) => patch({ bm: { pre_filter_cap: v } })} />
          </Group>
        )}

        <Group title="Filters">
          <Switch label="Left-right check" checked={c.filters.lr_check}
            tip="Matches right-to-left as well and drops pixels where the two disagree. Removes most wrong matches at edges; roughly doubles matching cost."
            onChange={(v) => patch({ filters: { lr_check: v } })} />
          {c.filters.lr_check && (
            <Slider label="Tolerance" value={c.filters.lr_tolerance_px} min={0.25} max={4} step={0.25}
              format={(v) => `${v} px`} onChange={(v) => patch({ filters: { lr_tolerance_px: v } })} />
          )}
          <Switch label="WLS smoothing" checked={c.filters.wls}
            tip="Edge-aware smoothing guided by the left image. The display shows the smooth map; measurements still ignore low-confidence pixels."
            onChange={(v) => patch({ filters: { wls: v } })} />
          {c.filters.wls && (
            <>
              <Slider label="Lambda" value={c.filters.wls_lambda} min={500} max={20000} step={500}
                onChange={(v) => patch({ filters: { wls_lambda: v } })} />
              <Slider label="Sigma" value={c.filters.wls_sigma} min={0.3} max={4} step={0.1}
                format={(v) => v.toFixed(1)} onChange={(v) => patch({ filters: { wls_sigma: v } })} />
            </>
          )}
          <Switch label="Temporal filter" checked={c.filters.temporal}
            tip="Averages each pixel over time and resets on real change. Removes flicker on still scenes without smearing motion."
            onChange={(v) => patch({ filters: { temporal: v } })} />
          {c.filters.temporal && (
            <Slider label="Responsiveness" value={c.filters.temporal_alpha} min={0.05} max={1} step={0.05}
              format={(v) => v.toFixed(2)} tip="1 = no averaging. Lower = steadier but slower to settle."
              onChange={(v) => patch({ filters: { temporal_alpha: v } })} />
          )}
        </Group>

        <Group title="Display">
          <Slider label="Color range, near" value={c.display.z_min_m} min={0.1} max={2} step={0.05}
            format={(v) => `${v.toFixed(2)} m`} onChange={(v) => patch({ display: { z_min_m: v } })} />
          <Slider label="Color range, far" value={c.display.z_max_m} min={1} max={15} step={0.25}
            format={(v) => `${v.toFixed(2)} m`} onChange={(v) => patch({ display: { z_max_m: v } })} />
          <Slider label="Overlay opacity" value={overlayOpacity} min={0.1} max={1} step={0.05}
            format={(v) => `${Math.round(v * 100)}%`} onChange={setOverlayOpacity} />
          <div className="space-y-1.5">
            <span className="text-[12px] text-muted">Colormap</span>
            <Select
              value={c.display.colormap}
              options={[
                { value: "turbo", label: "Turbo" },
                { value: "cividis", label: "Cividis (colorblind-safe)" },
                { value: "viridis", label: "Viridis" },
                { value: "inferno", label: "Inferno" },
              ]}
              onChange={(v) => patch({ display: { colormap: v } })}
            />
          </div>
        </Group>

      </div>
    </aside>
  );
}
