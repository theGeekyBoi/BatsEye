import { Camera, ChevronDown, CircleDot, FlaskConical, HelpCircle, Pause, Play, ScanLine, SlidersHorizontal, Square, Target, Video } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { clsx, fmtMs } from "../lib/format";
import type { AppState, FrameHeader, Mode } from "../lib/types";
import { Segmented, Tip } from "./ui";

interface Props {
  state: AppState;
  header: FrameHeader | null;
  connected: boolean;
  send: (m: Record<string, unknown>) => void;
  setMode: (m: Mode) => void;
  onCalibrate: () => void;
  onEvaluate: () => void;
  evalOpen: boolean;
  onHelp: () => void;
  settingsOpen: boolean;
  onToggleSettings: () => void;
  onChooseCameras: () => void;
}

export function TopBar({ state, header, connected, send, setMode, onCalibrate, onEvaluate, evalOpen, onHelp, settingsOpen, onToggleSettings, onChooseCameras }: Props) {
  const calib = state.calibration;
  const recording = header?.recording ?? state.recording;
  return (
    <header className="flex h-14 shrink-0 items-center gap-4 border-b border-line bg-panel/60 px-5 backdrop-blur">
      <div className="flex items-center gap-2.5">
        <Logo />
        <span className="text-[16px] font-semibold tracking-tight">BatsEye</span>
        <span className="hidden text-[12px] text-dim xl:inline">Real-time stereo depth</span>
      </div>

      <div className="mx-2 h-6 w-px bg-line" />
      <SourcePicker state={state} send={send} onChooseCameras={onChooseCameras} />

      <div className="flex flex-1 justify-center">
        <Segmented<Mode>
          value={state.config.processing.mode}
          onChange={setMode}
          options={[
            { value: "bm", label: "BM", hint: "Block Matching (1)" },
            { value: "sgbm", label: "SGBM", hint: "Semi-Global Block Matching (2)" },
            { value: "compare", label: "Compare", hint: "Both side by side (3 or C)" },
          ]}
        />
      </div>

      <Tip content={calib.loaded ? `${calib.path ?? ""}` : calib.message || "No calibration loaded"} side="bottom">
        <button
          onClick={onCalibrate}
          className={clsx("chip", calib.loaded ? "border-good/30 bg-good/10 text-good" : "border-warn/40 bg-warn/10 text-warn")}
        >
          <ScanLine size={13} />
          {calib.loaded
            ? calib.source === "synthetic"
              ? "Ideal calibration"
              : `Calibrated · ${(calib.rms_stereo ?? 0).toFixed(2)} px`
            : "Calibrate"}
        </button>
      </Tip>

      <div className="num flex items-center gap-4 text-[12px]">
        <span className="text-muted">
          <span className="text-ink">{header ? header.fps.toFixed(1) : "--"}</span> fps
        </span>
        <span className="text-muted">
          <span className="text-ink">{fmtMs(header?.latency_ms)}</span> ms
        </span>
      </div>

      <div className="flex items-center gap-1">
        <Tip content={state.paused ? "Resume (Space)" : "Pause (Space)"} side="bottom">
          <button className="btn btn-ghost btn-icon" onClick={() => send({ type: "pause", on: !state.paused })}>
            {state.paused ? <Play size={15} /> : <Pause size={15} />}
          </button>
        </Tip>
        <Tip content={recording ? "Stop recording (R)" : "Record raw stereo frames for replay (R)"} side="bottom">
          <button className={clsx("btn btn-ghost btn-icon", recording && "text-bad")} onClick={() => send({ type: "record", on: !recording })}>
            {recording ? <Square size={13} fill="currentColor" /> : <CircleDot size={15} />}
          </button>
        </Tip>
        <Tip content="Save snapshot: images plus 16-bit depth in mm (S)" side="bottom">
          <button className="btn btn-ghost btn-icon" onClick={() => send({ type: "snapshot" })}>
            <Camera size={15} />
          </button>
        </Tip>
        <Tip content="Experiments: collect accuracy, speed and reliability data for the report (E)" side="bottom">
          <button className={clsx("btn h-8 px-2.5", evalOpen ? "border-accent/50 text-accent" : "")} onClick={onEvaluate}>
            <Target size={14} /> Experiments
          </button>
        </Tip>
        <Tip content="Settings (,)" side="bottom">
          <button className={clsx("btn h-8 px-2.5", settingsOpen ? "border-accent/50 text-accent" : "")} onClick={onToggleSettings}>
            <SlidersHorizontal size={14} /> Settings
          </button>
        </Tip>
        <Tip content="Keyboard shortcuts (?)" side="bottom">
          <button className="btn btn-ghost btn-icon" onClick={onHelp}>
            <HelpCircle size={15} />
          </button>
        </Tip>
      </div>
      {!connected && <span className="chip border-bad/40 text-bad">Reconnecting</span>}
    </header>
  );
}

function SourcePicker({ state, send, onChooseCameras }: { state: AppState; send: (m: Record<string, unknown>) => void; onChooseCameras: () => void }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const h = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    window.addEventListener("mousedown", h);
    return () => window.removeEventListener("mousedown", h);
  }, []);
  const s = state.source;
  const label =
    s.kind === "live" ? "Live cameras" : s.kind === "synthetic" ? "Synthetic demo" : s.kind === "replay" ? `Replay · ${s.name}` : "No source";
  const pick = (m: Record<string, unknown>) => {
    send({ type: "source", ...m });
    setOpen(false);
  };
  return (
    <div ref={ref} className="relative">
      <button className="btn h-8 max-w-[260px]" onClick={() => setOpen(!open)}>
        <span className={clsx("h-1.5 w-1.5 shrink-0 rounded-full", s.status === "ok" ? "bg-good" : "bg-bad")} />
        <span className="truncate">{label}</span>
        <ChevronDown size={14} className="text-dim" />
      </button>
      {open && (
        <div className="absolute left-0 top-10 z-40 w-72 rounded-xl border border-line-strong bg-raised p-1.5 shadow-pop">
          <MenuItem icon={<Camera size={14} />} title="Live cameras"
            sub={`Cameras ${state.config.camera.left_index} (left) and ${state.config.camera.right_index} (right)`}
            onClick={() => pick({ kind: "live" })} />
          <MenuItem icon={<Video size={14} />} title="Choose cameras" sub="See every camera and pick left and right"
            onClick={() => { setOpen(false); onChooseCameras(); }} />
          <MenuItem icon={<FlaskConical size={14} />} title="Synthetic demo" sub="Rendered scene with exact ground truth" onClick={() => pick({ kind: "synthetic" })} />
          <div className="mx-2 my-1.5 border-t border-line" />
          <div className="px-2.5 pb-1 pt-0.5 text-[10.5px] uppercase tracking-[0.08em] text-dim">Recordings</div>
          {state.recordings.length === 0 && <div className="px-2.5 py-2 text-[12px] text-dim">None yet. Press record to make one.</div>}
          <div className="max-h-56 overflow-y-auto">
            {state.recordings.map((r) => (
              <MenuItem
                key={r.path}
                icon={<Play size={13} />}
                title={r.name}
                sub={`${r.frames} frames · ${r.fps} fps${r.calibrated ? " · calibrated" : ""}`}
                onClick={() => pick({ kind: "replay", path: r.path })}
              />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function MenuItem({ icon, title, sub, onClick }: { icon: React.ReactNode; title: string; sub: string; onClick: () => void }) {
  return (
    <button onClick={onClick} className="flex w-full items-start gap-2.5 rounded-lg px-2.5 py-2 text-left hover:bg-[#1d222a]">
      <span className="mt-0.5 text-muted">{icon}</span>
      <span>
        <span className="block text-[13px]">{title}</span>
        <span className="block text-[11.5px] text-dim">{sub}</span>
      </span>
    </button>
  );
}

export function Logo() {
  return (
    <svg width="26" height="26" viewBox="0 0 32 32" aria-hidden>
      <rect width="32" height="32" rx="8" fill="#161A20" stroke="#2E3540" />
      <circle cx="11" cy="16" r="5.5" fill="none" stroke="#5B93FF" strokeWidth="2.2" />
      <circle cx="21" cy="16" r="5.5" fill="none" stroke="#E7EAEF" strokeWidth="2.2" />
      <circle cx="11" cy="16" r="1.7" fill="#5B93FF" />
      <circle cx="21" cy="16" r="1.7" fill="#E7EAEF" />
    </svg>
  );
}
