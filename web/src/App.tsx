import * as RTooltip from "@radix-ui/react-tooltip";
import { CameraOff, FlaskConical, Layers, MousePointer2, RefreshCw, ScanLine, Video } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CalibrationWizard } from "./components/CalibrationWizard";
import { CameraPicker } from "./components/CameraPicker";
import { ExperimentsPanel } from "./components/ExperimentsPanel";
import { EmptyState, HelpOverlay, Toasts, Waiting } from "./components/Overlays";
import { PerfStrip } from "./components/PerfStrip";
import { PinsPanel } from "./components/PinsPanel";
import { SettingsPanel } from "./components/SettingsPanel";
import { StereoPanel } from "./components/StereoPanel";
import { Logo, TopBar } from "./components/TopBar";
import { Tip } from "./components/ui";
import { Roi, ViewPanel } from "./components/ViewPanel";
import { ALGO_LABEL, ALGO_NAME, clsx, fmtM, fmtMs, fmtPct, fmtSigma } from "./lib/format";
import type { Algo, AppState, Geometry, Mode, Pin, Readings } from "./lib/types";
import { useBatsEye } from "./lib/useBatsEye";

function usePersisted<T>(key: string, init: T): [T, (v: T) => void] {
  const [v, setV] = useState<T>(() => {
    try {
      const s = localStorage.getItem(key);
      return s ? (JSON.parse(s) as T) : init;
    } catch {
      return init;
    }
  });
  const set = useCallback((x: T) => {
    setV(x);
    try {
      localStorage.setItem(key, JSON.stringify(x));
    } catch {
      /* storage unavailable */
    }
  }, [key]);
  return [v, set];
}

export default function App() {
  const be = useBatsEye();
  const { state, frame, send, patchSettings } = be;
  const header = frame.header;

  const [overlay, setOverlay] = usePersisted("be.overlay", false);
  const [overlayOpacity, setOverlayOpacity] = usePersisted("be.overlayOpacity", 0.6);
  const [guides, setGuides] = usePersisted("be.guides", true);
  const [hover, setHover] = useState<{ x: number; y: number } | null>(null);
  const [pins, setPins] = useState<Pin[]>([]);
  const [measure, setMeasure] = useState<[number, number] | null>(null);
  const lastShift = useRef<number | null>(null);
  const [calibOpen, setCalibOpen] = useState(false);
  const [tab, setTab] = usePersisted<Tab>("be.tab", "measure");
  const evalOpen = tab === "experiments";
  const settingsOpen = tab === "settings";
  const setEvalOpen = (on: boolean) => setTab(on ? "experiments" : "measure");
  const setSettingsOpen = (on: boolean) => setTab(on ? "settings" : "measure");
  const [roi, setRoi] = useState<Roi | null>(null);
  const [help, setHelp] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const openPicker = useCallback(() => {
    be.setProbed(null);
    setPickerOpen(true);
  }, [be]);

  const mode: Mode = state?.config.processing.mode ?? "sgbm";
  const algos: Algo[] = mode === "compare" ? ["bm", "sgbm"] : [mode];

  // hover -> server, at most once per animation frame
  const raf = useRef(0);
  const onHover = useCallback((p: { x: number; y: number } | null) => {
    setHover(p);
    cancelAnimationFrame(raf.current);
    raf.current = requestAnimationFrame(() => send({ type: "hover", x: p?.x ?? null, y: p?.y ?? null }));
  }, [send]);

  useEffect(() => {
    send({ type: "pins", points: pins });
  }, [pins, send, be.connected]);

  const addPin = useCallback((p: { x: number; y: number }, measureIt: boolean) => {
    setPins((prev) => {
      let list = prev.length >= 5 ? prev.slice(1) : prev;
      const used = new Set(list.map((q) => q.id));
      const id = [1, 2, 3, 4, 5].find((i) => !used.has(i)) ?? 1;
      list = [...list, { id, ...p }];
      if (measureIt) {
        if (lastShift.current != null && list.some((q) => q.id === lastShift.current)) {
          setMeasure([lastShift.current, id]);
          lastShift.current = null;
        } else lastShift.current = id;
      }
      return list;
    });
  }, []);

  const pinReadings = useMemo(() => {
    const m = new Map<number, Readings>();
    header?.pins?.forEach((p) => m.set(p.id, p));
    return m;
  }, [header]);

  const setMode = useCallback((m: Mode) => patchSettings({ processing: { mode: m } }), [patchSettings]);

  // keyboard shortcuts
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (t && (t.tagName === "INPUT" || t.tagName === "SELECT" || t.tagName === "TEXTAREA")) return;
      if (pickerOpen) return;
      if (calibOpen) {
        if (e.key === "Escape") { send({ type: "calib", action: "stop" }); setCalibOpen(false); }
        return;
      }
      const k = e.key.toLowerCase();
      if (k === "1") setMode("bm");
      else if (k === "2") setMode("sgbm");
      else if (k === "3") setMode("compare");
      else if (k === "c") setMode(mode === "compare" ? "sgbm" : "compare");
      else if (k === "o") setOverlay(!overlay);
      else if (k === "g") setGuides(!guides);
      else if (k === " ") { e.preventDefault(); send({ type: "pause", on: !state?.paused }); }
      else if (k === "r") send({ type: "record", on: !(header?.recording ?? state?.recording) });
      else if (k === "s") send({ type: "snapshot" });
      else if (k === "e") setEvalOpen(!evalOpen);
      else if (k === "k") setCalibOpen(true);
      else if (k === "?") setHelp(true);
      else if (k === ",") setSettingsOpen(!settingsOpen);
      else if (k === "escape") { setPins([]); setMeasure(null); setHelp(false); setRoi(null); }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pickerOpen, calibOpen, tab, mode, overlay, guides, state?.paused, state?.recording, header?.recording, send, setMode, setOverlay, setGuides]);

  if (!state) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3">
        <Logo />
        <div className="text-[14px] text-muted">{be.connected ? "Loading" : "Connecting to the BatsEye engine"}</div>
        {!be.connected && <div className="text-[12px] text-dim">Is <code className="num">python -m batseye</code> running?</div>}
      </div>
    );
  }

  const src = state.source;
  const depthMode = header?.mode === "depth";
  const camProblem = src.kind === "live" && (src.cameras ?? []).some((c) => !c.opened || c.black);
  const sourceDown = src.kind === "none" || (src.kind === "live" && src.status !== "ok" && !header);
  const empty = (() => {
    if (sourceDown)
      return (
        <EmptyState icon={<CameraOff size={18} />} title="Cameras not available"
          actions={<>
            <button className="btn btn-primary" onClick={openPicker}><Video size={14} /> Choose cameras</button>
            <button className="btn" onClick={() => send({ type: "camera", action: "retry" })}><RefreshCw size={14} /> Retry</button>
            <button className="btn" onClick={() => send({ type: "source", kind: "synthetic" })}><FlaskConical size={14} /> Use synthetic demo</button>
          </>}>
          {src.error || state.source_error || "Check both webcams are plugged in, then pick their indices under Settings, Cameras."}
        </EmptyState>
      );
    if (header?.mode === "uncalibrated")
      return (
        <EmptyState title="Calibrate to see depth"
          actions={<>
            <button className="btn btn-primary" onClick={() => setCalibOpen(true)}><ScanLine size={14} /> Calibrate</button>
            <button className="btn" onClick={() => send({ type: "source", kind: "synthetic" })}><FlaskConical size={14} /> Try the demo</button>
          </>}>
          {state.calibration.message || "No calibration matches this camera resolution."} The stereo view below shows the raw feeds meanwhile.
        </EmptyState>
      );
    if (state.status === "error") return <EmptyState title="Processing error">{state.error}</EmptyState>;
    return <Waiting label="Waiting for frames" />;
  })();

  const geo = state.geometry && "f_px" in state.geometry ? (state.geometry as Geometry) : null;
  const crop = depthMode && geo ? (geo.crop_x ?? 0) / geo.proc_size[0] : 0;
  const stereo = frame.bitmaps.stereo;
  const primary = algos[algos.length - 1];
  const common = {
    hover, readings: hover ? be.hoverNow : null, algos, onHover, pins, measure, onPin: addPin,
    roiMode: evalOpen, roi, onRoi: setRoi,
  };
  const legend = { colormap: state.colormap, zMin: state.config.display.z_min_m, zMax: state.config.display.z_max_m };
  return (
    <RTooltip.Provider>
      <div className="flex h-full flex-col">
        <TopBar
          state={state} header={header} connected={be.connected} send={send} setMode={setMode}
          onCalibrate={() => setCalibOpen(true)} onEvaluate={() => setEvalOpen(!evalOpen)} evalOpen={evalOpen}
          onHelp={() => setHelp(true)}
          settingsOpen={settingsOpen} onToggleSettings={() => setSettingsOpen(!settingsOpen)}
          onChooseCameras={openPicker}
        />
        {camProblem && !sourceDown && (
          <div className="mx-3 mt-3 flex items-center gap-3 rounded-xl border border-warn/40 bg-warn/10 px-4 py-2.5 text-[13px] text-warn">
            <CameraOff size={15} />
            <span className="flex-1">{src.error || "One of the cameras has no picture."}</span>
            <button className="btn h-7" onClick={openPicker}><Video size={14} /> Choose cameras</button>
          </div>
        )}
        <main className="flex min-h-0 flex-1 gap-3 p-3">
          <div className="flex min-w-0 flex-1 flex-col gap-3">
            <div className="flex min-h-0 flex-[1.6] gap-3">
              <ViewPanel
                {...common}
                title="Live feed"
                meta="left camera"
                image={stereo && !sourceDown ? { bmp: stereo, sx: 0, sw: stereo.width / 2 } : undefined}
                blend={overlay && depthMode && frame.bitmaps[`depth_${primary}`]
                  ? { bmp: frame.bitmaps[`depth_${primary}`], alpha: overlayOpacity } : undefined}
                crop={0}
                strip={crop}
                right={depthMode && (
                  <Tip content="Blend the depth map over the live feed (O)">
                    <button onClick={() => setOverlay(!overlay)} className={clsx("btn btn-ghost h-7 shrink-0 px-2 text-[12px]", overlay && "text-accent")}>
                      <Layers size={14} /> Depth overlay
                    </button>
                  </Tip>
                )}
                empty={sourceDown ? empty : <Waiting label="Waiting for frames" />}
                footer={depthMode ? <span className="truncate"><MousePointer2 size={11} className="mr-1 inline" />Hover for distance · click to pin · shift-click two pins to measure</span> : undefined}
              />
              {algos.map((a, i) => (
                <ViewPanel
                  key={a}
                  {...common}
                  title={<Tip content={ALGO_NAME[a]}><span>{ALGO_LABEL[a]} depth</span></Tip>}
                  meta={[
                    header?.ms?.[a] != null && `${fmtMs(header.ms[a])} ms`,
                    header?.valid?.[a] != null && `${fmtPct(header.valid[a])} measured`,
                    header?.gt?.[a]?.median_rel_err != null && `${fmtPct(header.gt[a]!.median_rel_err, 1)} err`,
                  ].filter(Boolean).join(" · ")}
                  image={depthMode && frame.bitmaps[`depth_${a}`] ? { bmp: frame.bitmaps[`depth_${a}`] } : undefined}
                  crop={crop}
                  legend={i === algos.length - 1 ? legend : undefined}
                  empty={empty}
                />
              ))}
            </div>
            <div className="flex min-h-0 flex-1 [&>*]:flex-1">
              <StereoPanel
                bitmap={stereo}
                rectified={depthMode}
                guides={guides}
                onToggleGuides={() => setGuides(!guides)}
                skewMs={header?.skew_ms}
                source={src}
              />
            </div>
          </div>

          <aside className="panel flex min-h-0 w-[340px] shrink-0 flex-col overflow-hidden">
            <div className="flex h-10 shrink-0 items-center gap-1 border-b border-line px-2">
              {(["measure", "experiments", "settings"] as Tab[]).map((t) => (
                <button key={t} onClick={() => setTab(t)}
                  className={clsx("h-7 flex-1 rounded-md text-[12.5px] font-medium capitalize transition-colors",
                    tab === t ? "bg-accent/15 text-accent" : "text-muted hover:text-ink")}>
                  {t}
                </button>
              ))}
            </div>
            {tab === "measure" && (
              <div className="flex min-h-0 flex-1 flex-col">
                <HoverCard readings={hover ? be.hoverNow : null} algos={algos} active={!!hover} depth={depthMode} />
                <PinsPanel
                  bare
                  pins={pins} readings={pinReadings} algos={algos} measure={measure} setMeasure={setMeasure}
                  onRemove={(id) => { setPins(pins.filter((p) => p.id !== id)); if (measure?.includes(id)) setMeasure(null); }}
                  onClear={() => { setPins([]); setMeasure(null); }}
                />
                <GeometryCard state={state} />
              </div>
            )}
            {tab === "experiments" && (
              <ExperimentsPanel state={state} header={header} roi={roi} setRoi={setRoi} send={send} />
            )}
            {tab === "settings" && (
              <SettingsPanel embedded state={state} patch={patchSettings} send={send} overlayOpacity={overlayOpacity}
                setOverlayOpacity={setOverlayOpacity} onChooseCameras={openPicker} onClose={() => setTab("measure")} />
            )}
          </aside>
        </main>
        <div className="px-3 pb-3">
          <PerfStrip header={depthMode ? header : null} algos={algos} history={be.fpsHistory.current} />
        </div>
        <Toasts toasts={be.toasts} />
        {help && <HelpOverlay onClose={() => setHelp(false)} />}
        {pickerOpen && <CameraPicker state={state} probed={be.probed} send={send} onClose={() => setPickerOpen(false)} />}
        {calibOpen && (
          <CalibrationWizard
            state={state} calib={header?.calib} bitmap={header?.mode === "calibration" ? frame.bitmaps.stereo : undefined}
            send={send} patch={patchSettings} onClose={() => setCalibOpen(false)}
          />
        )}
      </div>
    </RTooltip.Provider>
  );
}

type Tab = "measure" | "experiments" | "settings";

function HoverCard({ readings, algos, active, depth }: { readings: Readings | null; algos: Algo[]; active: boolean; depth: boolean }) {
  const primary = algos[algos.length - 1];
  const r = readings?.[primary];
  return (
    <div className="shrink-0 border-b border-line px-4 py-3">
      <div className="mb-1.5 text-[12px] font-semibold uppercase tracking-[0.06em] text-muted">At the cursor</div>
      {!depth ? (
        <p className="text-[12px] text-dim">Depth appears once the cameras are calibrated.</p>
      ) : !active ? (
        <p className="text-[12px] text-dim">Hover over the live feed or a depth map to read the distance of any point.</p>
      ) : readings?.outside ? (
        <p className="text-[12px] text-muted">Only the left camera sees this spot, so it has no depth.</p>
      ) : (
        <div className="space-y-1">
          {algos.map((a) => {
            const ra = readings?.[a];
            return (
              <div key={a} className="flex items-baseline gap-2">
                <span className="w-11 text-[11px] font-semibold uppercase text-dim">{ALGO_LABEL[a]}</span>
                <span className={clsx("num", a === primary ? "text-[22px] font-medium" : "text-[15px] text-muted")}>{fmtM(ra?.z)}</span>
                <span className="num text-[12px] text-muted">{fmtSigma(ra?.sigma)}</span>
                {ra?.estimated && <span className="chip h-5 border-warn/40 px-1.5 text-[10.5px] text-warn">estimate</span>}
              </div>
            );
          })}
          <div className="num text-[11.5px] text-dim">
            straight-line distance {fmtM(r?.range)}
            {readings?.truth && <span className="ml-2 text-good">truth {fmtM(readings.truth.z, 3)}</span>}
          </div>
        </div>
      )}
    </div>
  );
}

function GeometryCard({ state }: { state: AppState }) {
  const g = state.geometry && "f_px" in state.geometry ? (state.geometry as Geometry) : null;
  const c = state.calibration;
  const rows: [string, string][] = g
    ? [
        ["Baseline", `${(g.baseline_m * 1000).toFixed(1)} mm`],
        ["Focal length", `${g.f_px.toFixed(0)} px`],
        ["Processing", `${g.proc_size[0]} × ${g.proc_size[1]}`],
        ["Disparities", `${g.num_disparities} (from ${g.min_depth_m.toFixed(2)} m)`],
        ["±1σ at 1 m / 3 m", `${sig(1, g, state)} / ${sig(3, g, state)}`],
      ]
    : [["Status", c.loaded ? "Loading" : "Not calibrated"]];
  return (
    <div className="shrink-0 border-t border-line px-4 py-3">
      <div className="mb-2 text-[12px] font-semibold uppercase tracking-[0.06em] text-muted">Geometry</div>
      <dl className="space-y-1.5">
        {rows.map(([k, v]) => (
          <div key={k} className="flex justify-between gap-3 text-[12px]">
            <dt className="text-muted">{k}</dt>
            <dd className="num text-ink">{v}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function sig(z: number, g: { f_px: number; baseline_m: number }, state: { config: { processing: { sigma_d_px: number } } }) {
  const s = (z * z * state.config.processing.sigma_d_px) / (g.f_px * g.baseline_m);
  return s < 0.1 ? `${(s * 1000).toFixed(0)} mm` : `${(s * 100).toFixed(1)} cm`;
}
