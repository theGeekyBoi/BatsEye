import { Check, ChevronDown, ChevronRight, Download, Loader2, Lock, MonitorUp, RotateCcw, SkipForward, Undo2, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { fitRect, prepCanvas, safeDraw, useCanvasSize } from "../lib/canvas";
import { clsx } from "../lib/format";
import type { AppState, CalibCheck, CalibStatus, Config, DeepPartial } from "../lib/types";
import { Switch } from "./ui";

type Step = 1 | 2 | 3;
const DESIGN_SQUARE_MM = 28; // square size in the board PDF when printed at 100%

const GRADE_STYLE: Record<string, { cls: string; text: string }> = {
  Excellent: { cls: "border-good/40 bg-good/10 text-good", text: "Ready to use. Depth readings will be as accurate as these cameras allow." },
  Good: { cls: "border-good/40 bg-good/10 text-good", text: "Ready to use. Depth readings will be accurate." },
  Usable: { cls: "border-warn/40 bg-warn/10 text-warn", text: "Works, but depth will be less precise. Capturing a few more poses usually improves it." },
  Poor: { cls: "border-bad/40 bg-bad/10 text-bad", text: "Not reliable yet. Usual causes: the board isn't flat, the square size is wrong, or a camera moved during capture." },
};

export function CalibrationWizard({
  state, calib, bitmap, send, patch, onClose,
}: {
  state: AppState;
  calib?: CalibStatus;
  bitmap?: ImageBitmap;
  send: (m: Record<string, unknown>) => void;
  patch: (p: DeepPartial<Config>) => void;
  onClose: () => void;
}) {
  const [step, setStep] = useState<Step>(1);
  const [autoAdvance, setAutoAdvance] = useState(true);
  const live = state.source.kind === "live";

  useEffect(() => {
    if (step >= 2) send({ type: "calib", action: "start" });
    // no captures while the result is on screen, or they would replace it
    send({ type: "calib", action: "hold", on: step === 3 });
  }, [step, send]);
  const close = () => {
    send({ type: "calib", action: "stop" });
    onClose();
  };
  const n = calib?.captures ?? 0;
  const minViews = calib?.min_views ?? 8;

  return (
    <div className="fixed inset-0 z-40 flex flex-col bg-bg/95 backdrop-blur-sm">
      <div className="flex h-14 shrink-0 items-center gap-6 border-b border-line px-6">
        <span className="text-[15px] font-semibold">Calibrate cameras</span>
        <ol className="flex items-center gap-2 text-[12.5px]">
          {(["Set up", "Capture 10 poses", "Result"] as const).map((label, i) => {
            const k = (i + 1) as Step;
            const reachable = k <= step || (k === 3 && n >= minViews) || k === 2;
            return (
              <li key={label} className="flex items-center gap-2">
                <button
                  onClick={() => reachable && setStep(k)}
                  className={clsx("flex items-center gap-2 rounded-full px-2.5 py-1",
                    step === k ? "bg-accent/15 text-accent" : k < step ? "text-ink" : "text-dim")}
                >
                  <span className={clsx("flex h-5 w-5 items-center justify-center rounded-full border text-[11px]",
                    step === k ? "border-accent" : "border-line-strong")}>
                    {k < step ? <Check size={11} /> : k}
                  </span>
                  {label}
                </button>
                {i < 2 && <ChevronRight size={14} className="text-line-strong" />}
              </li>
            );
          })}
        </ol>
        <button onClick={close} className="btn btn-ghost btn-icon ml-auto"><X size={16} /></button>
      </div>

      {step === 1 && <SetupStep state={state} live={live} send={send} patch={patch} onNext={() => setStep(2)} />}
      {step === 2 && (
        <CaptureStep calib={calib} bitmap={bitmap} send={send} onNext={() => setStep(3)}
          autoAdvance={autoAdvance} onRestart={() => setAutoAdvance(true)} />
      )}
      {step === 3 && <ResultStep calib={calib} send={send} onBack={() => { setAutoAdvance(false); setStep(2); }} onDone={onClose} />}
    </div>
  );
}

// ------------------------------------------------------------------ step 1
function SetupStep({ state, live, send, patch, onNext }: {
  state: AppState; live: boolean; send: (m: Record<string, unknown>) => void;
  patch: (p: DeepPartial<Config>) => void; onNext: () => void;
}) {
  const b = state.config.board;
  const cam = state.config.camera;
  const [bar, setBar] = useState(() => (b.square_mm / DESIGN_SQUARE_MM * 100).toFixed(1));
  const [advanced, setAdvanced] = useState(false);
  const barNum = Number(bar);
  const barValid = isFinite(barNum) && barNum > 50 && barNum < 150;
  const computedSquare = barValid ? (DESIGN_SQUARE_MM * barNum) / 100 : null;
  const lowRes = cam.width < 1280;

  return (
    <div className="mx-auto w-full max-w-3xl flex-1 space-y-5 overflow-y-auto p-8">
      <h2 className="text-[22px] font-semibold tracking-tight">Three quick checks, then 10 guided poses</h2>

      <Card n={1} title="Measure the 100 mm bar on your printed sheet">
        <p>Printers often shrink pages. Measure the black bar under the board with a ruler and type what you get.</p>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2">
            <span className="text-ink">The bar measures</span>
            <input className="input num w-24" value={bar} onChange={(e) => setBar(e.target.value)} />
            <span className="text-ink">mm</span>
          </label>
          <button
            className="btn btn-primary"
            disabled={!computedSquare || Math.abs(computedSquare - b.square_mm) < 0.01}
            onClick={() => computedSquare && patch({ board: { square_mm: Math.round(computedSquare * 100) / 100 } })}
          >
            Apply
          </button>
          <span className="num text-[12.5px] text-muted">
            Square size in use: <span className="text-ink">{b.square_mm.toFixed(2)} mm</span>
            {computedSquare && Math.abs(computedSquare - b.square_mm) >= 0.01 && <> (will become {computedSquare.toFixed(2)} mm)</>}
          </span>
        </div>
        {(b.square_mm < 15 || b.square_mm > 40) && (
          <p className="mt-2 rounded-lg border border-bad/40 bg-bad/10 px-3 py-2 text-[12.5px] text-bad">
            {b.square_mm.toFixed(1)} mm doesn't look like a square on the printed board (about 28 mm at 100%).
            Enter the bar measurement above and press Apply.
          </p>
        )}
        <div className="mt-2 flex gap-2 text-[12px]">
          <a className="text-accent hover:underline" href="/api/board.pdf"><Download size={12} className="mr-1 inline" />Print a new board</a>
          <span className="text-dim">(print at "Actual size" / 100%)</span>
        </div>
        <button className="mt-2 flex items-center gap-1 text-[12px] text-dim hover:text-muted" onClick={() => setAdvanced(!advanced)}>
          <ChevronDown size={12} className={clsx(!advanced && "-rotate-90")} /> Different board?
        </button>
        {advanced && (
          <div className="mt-2 grid grid-cols-3 gap-3">
            <NumField label="Squares across" value={b.squares_x} onChange={(v) => patch({ board: { squares_x: Math.round(v) } })} />
            <NumField label="Squares down" value={b.squares_y} onChange={(v) => patch({ board: { squares_y: Math.round(v) } })} />
            <NumField label="Square size (mm)" value={b.square_mm} step={0.1} onChange={(v) => patch({ board: { square_mm: v } })} />
          </div>
        )}
      </Card>

      <Card n={2} title="Cameras fixed side by side, pointing the same way">
        <p>Both webcams must be firmly attached to something, lenses level and parallel, and must not move during or after calibration.</p>
      </Card>

      <Card n={3} title="Camera settings">
        <div className="flex flex-wrap items-center gap-2">
          <span className="num rounded-md border border-line px-2 py-1 text-[12.5px]">
            {cam.width}×{cam.height}
          </span>
          {lowRes ? (
            <button className="btn" onClick={() => patch({ camera: { width: 1280, height: 720 } })}>
              <MonitorUp size={14} /> Use 1280×720 (recommended)
            </button>
          ) : (
            <span className="text-[12.5px] text-good">Good resolution for calibration</span>
          )}
          <button className="btn" disabled={!live} onClick={() => send({ type: "camera", action: "lock" })}>
            <Lock size={14} /> Lock exposure and focus
          </button>
        </div>
        <p className="mt-2 text-[12px] text-dim">
          Calibrate at the resolution you'll use: a calibration only applies to that resolution.
          {!live && " Switch the source to Live cameras first."}
        </p>
      </Card>

      <button className="btn btn-primary h-11 w-full justify-center text-[15px]" onClick={onNext}>
        Start the guided capture <ChevronRight size={16} />
      </button>
    </div>
  );
}

// ------------------------------------------------------------------ step 2
function CaptureStep({ calib, bitmap, send, onNext, autoAdvance, onRestart }: {
  calib?: CalibStatus; bitmap?: ImageBitmap; send: (m: Record<string, unknown>) => void; onNext: () => void;
  autoAdvance: boolean; onRestart: () => void;
}) {
  const { ref, size } = useCanvasSize<HTMLDivElement>();
  const c = useRef<HTMLCanvasElement>(null);
  const [flashAt, setFlashAt] = useState(0);
  // show only the left camera large: that's the view the target box is drawn on
  const rect = useMemo(() => fitRect(size.w, size.h, (bitmap?.width ?? 1920) / 2, bitmap?.height ?? 540), [size, bitmap?.width, bitmap?.height]);
  const guide = calib?.guide;
  const n = calib?.captures ?? 0;
  const minViews = calib?.min_views ?? 8;

  useEffect(() => {
    if (calib?.flash) setFlashAt(Date.now());
  }, [calib?.flash, calib?.captures]);
  useEffect(() => {
    if (!c.current || !size.w) return;
    const ctx = prepCanvas(c.current, size.w, size.h, size.dpr);
    if (!ctx || !bitmap) return;
    safeDraw(ctx, bitmap, 0, 0, bitmap.width / 2, bitmap.height, rect.x, rect.y, rect.w, rect.h);
  }, [bitmap, rect, size]);
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if (e.key === "Enter") send({ type: "calib", action: "capture" });
      if (e.key === "Backspace") send({ type: "calib", action: "undo" });
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [send]);
  // When every pose is done, move on to the result by itself. The timer must
  // survive re-renders (frames arrive ~15x a second), so it's only cleared on unmount.
  const completeRef = useRef(false);
  const onNextRef = useRef(onNext);
  onNextRef.current = onNext;
  const timer = useRef<number | undefined>();
  useEffect(() => () => clearTimeout(timer.current), []);
  useEffect(() => {
    if (autoAdvance && guide?.complete && n >= minViews && !completeRef.current) {
      completeRef.current = true;
      timer.current = window.setTimeout(() => onNextRef.current(), 1200);
    }
  }, [autoAdvance, guide?.complete, n, minViews]);
  const flashing = Date.now() - flashAt < 300;
  const cur = guide?.current;

  return (
    <div className="flex min-h-0 flex-1 gap-5 p-5">
      <div className="panel relative flex min-w-0 flex-1 flex-col overflow-hidden">
        <div className="shrink-0 border-b border-line px-5 py-3">
          {cur ? (
            <>
              <div className="text-[12px] font-medium uppercase tracking-[0.08em] text-accent">
                Pose {cur.n} of {guide?.total}: {cur.title}
              </div>
              <div className="mt-0.5 text-[17px] font-medium leading-snug">{cur.instruction}</div>
            </>
          ) : autoAdvance ? (
            <div className="text-[17px] font-medium text-good">All poses captured. Working out the calibration...</div>
          ) : (
            <div className="text-[17px] font-medium text-good">All 10 poses done. Extra poses are optional: vary position and tilt, then see the result.</div>
          )}
        </div>
        <div ref={ref} className="relative min-h-0 flex-1">
          <canvas ref={c} className="absolute inset-0 h-full w-full" />
          <div className={clsx("pointer-events-none absolute inset-0 bg-white transition-opacity duration-200", flashing ? "opacity-25" : "opacity-0")} />
          {!bitmap && (
            <div className="absolute inset-0 flex items-center justify-center gap-2 text-[13px] text-muted">
              <Loader2 size={16} className="animate-spin" /> Starting cameras
            </div>
          )}
        </div>
        <div className="flex min-h-[52px] shrink-0 items-center gap-4 border-t border-line px-5 py-2">
          <span className={clsx("text-[15px] font-medium", calib?.ready ? "text-good" : calib?.matched ? "text-accent" : "text-warn")}>
            {calib?.hint ?? "Waiting for the cameras"}
          </span>
          <span className="ml-auto flex shrink-0 items-center gap-2">
            <SeeChip label="Left" sees={!!calib?.left_sees} />
            <SeeChip label="Right" sees={!!calib?.right_sees} />
          </span>
        </div>
      </div>

      <aside className="flex w-[290px] shrink-0 flex-col gap-4">
        <div className="panel p-4">
          <div className="mb-3 flex items-baseline justify-between">
            <span className="panel-title">Poses</span>
            <span className="num text-[13px] text-muted">{guide?.done ?? 0} / {guide?.total ?? 10}</span>
          </div>
          <ol className="space-y-1">
            {(guide?.poses ?? []).map((p) => (
              <li key={p.key} className={clsx("flex items-center gap-2.5 rounded-lg px-2 py-1.5 text-[13px]",
                p.state === "current" && "bg-accent/10 text-ink")}>
                <span className={clsx("flex h-5 w-5 shrink-0 items-center justify-center rounded-full border text-[10.5px]",
                  p.state === "done" ? "border-good bg-good/20 text-good" :
                    p.state === "current" ? "border-accent text-accent" :
                      p.state === "skipped" ? "border-line-strong text-dim line-through" : "border-line-strong text-dim")}>
                  {p.state === "done" ? <Check size={11} /> : p.n}
                </span>
                <span className={clsx(p.state === "todo" || p.state === "skipped" ? "text-muted" : "", p.state === "skipped" && "line-through")}>
                  {p.title}
                </span>
              </li>
            ))}
          </ol>
          <div className="mt-3 grid grid-cols-3 gap-1.5">
            <button className="btn justify-center px-0" disabled={!cur} onClick={() => send({ type: "calib", action: "skip" })} title="Skip this pose">
              <SkipForward size={14} /> Skip
            </button>
            <button className="btn justify-center px-0" disabled={n === 0} onClick={() => send({ type: "calib", action: "undo" })} title="Undo last capture (Backspace)">
              <Undo2 size={14} /> Undo
            </button>
            <button className="btn justify-center px-0" onClick={() => { completeRef.current = false; onRestart(); send({ type: "calib", action: "reset" }); }} title="Start over">
              <RotateCcw size={14} /> Restart
            </button>
          </div>
        </div>
        <div className="panel space-y-2 p-4 text-[12px] leading-snug text-muted">
          <Switch label="Capture automatically" checked={calib?.auto ?? true} onChange={(v) => send({ type: "calib", action: "auto", on: v })} />
          <p>Line the board up with the dashed box and pause. It turns green and captures by itself. Press <span className="kbd">Enter</span> to capture by hand.</p>
          <p>Hold the board by its edges so your fingers don't cover the pattern.</p>
        </div>
        <button className="btn btn-primary mt-auto h-10 justify-center text-[14px]" disabled={n < minViews} onClick={onNext}>
          {n < minViews ? `${minViews - n} more to go` : guide?.complete ? "See the result" : "Finish early"} <ChevronRight size={16} />
        </button>
      </aside>
    </div>
  );
}

// ------------------------------------------------------------------ step 3
function ResultStep({ calib, send, onBack, onDone }: {
  calib?: CalibStatus; send: (m: Record<string, unknown>) => void; onBack: () => void; onDone: () => void;
}) {
  const [ruler, setRuler] = useState("");
  const [details, setDetails] = useState(false);
  const asked = useRef(-1); // capture count we last asked a solve for
  const res = calib?.result;
  useEffect(() => {
    if (calib && !calib.result && !calib.solving && asked.current !== calib.captures) {
      asked.current = calib.captures;
      send({ type: "calib", action: "solve" });
    }
  }, [calib, send]);
  const solving = !res || calib?.solving;
  const style = GRADE_STYLE[res?.grade ?? ""] ?? GRADE_STYLE.Poor;

  return (
    <div className="mx-auto w-full max-w-3xl flex-1 space-y-5 overflow-y-auto p-8">
      {solving ? (
        <div className="flex h-60 flex-col items-center justify-center gap-3 text-[14px] text-muted">
          <Loader2 size={22} className="animate-spin" /> Working out the calibration...
        </div>
      ) : res.error ? (
        <div className="panel space-y-3 p-6">
          <div className="text-[17px] font-medium text-bad">Couldn't calibrate</div>
          <p className="text-[13px] text-muted">{res.error}</p>
          <button className="btn" onClick={onBack}>Back to capture</button>
        </div>
      ) : (
        <>
          <div className={clsx("rounded-2xl border p-6", style.cls)}>
            <div className="text-[12px] font-semibold uppercase tracking-[0.1em] opacity-80">Calibration quality</div>
            <div className="mt-1 text-[34px] font-semibold leading-tight">{res.grade}</div>
            <p className="mt-1 text-[14px] text-ink">{style.text}</p>
            <div className="num mt-3 flex flex-wrap gap-x-5 gap-y-1 text-[12.5px] text-muted">
              <span>Camera spacing {((res.calibration?.baseline_m ?? 0) * 1000).toFixed(1)} mm</span>
              <span>{res.used_views} views used</span>
              {res.pruned > 0 && <span>{res.pruned} weak views removed automatically</span>}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            {res.passed ? (
              <button className="btn btn-primary h-11 px-6 text-[15px]" onClick={() => { send({ type: "calib", action: "save" }); onDone(); }}>
                <Check size={16} /> Save and start measuring depth
              </button>
            ) : (
              <button className="btn h-11 px-5" onClick={() => { send({ type: "calib", action: "save", force: true }); onDone(); }}>
                Save anyway
              </button>
            )}
            <button className={clsx("btn h-11 px-5", !res.passed && "btn-primary")} onClick={onBack}>
              Capture more poses
            </button>
          </div>

          <div className="panel">
            <button className="flex w-full items-center justify-between px-5 py-3 text-left" onClick={() => setDetails(!details)}>
              <span className="panel-title">Details</span>
              <ChevronDown size={14} className={clsx("text-dim transition-transform", !details && "-rotate-90")} />
            </button>
            {details && (
              <div className="space-y-4 px-5 pb-5">
                <table className="w-full text-[13px]">
                  <thead className="text-left text-[11px] uppercase tracking-[0.08em] text-dim">
                    <tr><th className="py-2 font-medium">Check</th><th className="py-2 font-medium">Value</th><th className="py-2 font-medium">Good below</th><th className="py-2 font-medium">Grade</th></tr>
                  </thead>
                  <tbody>{res.checks.map((c) => <CheckRow key={c.name} c={c} />)}</tbody>
                </table>
                <div className="flex flex-wrap items-end gap-3">
                  <label className="space-y-1.5">
                    <span className="text-[12px] text-muted">Optional: lens-to-lens distance measured with a ruler (mm)</span>
                    <input className="input num w-48" value={ruler} onChange={(e) => setRuler(e.target.value)} placeholder="e.g. 100" />
                  </label>
                  <button className="btn" disabled={!ruler} onClick={() => send({ type: "calib", action: "solve", ruler_baseline_mm: Number(ruler) })}>
                    Compare
                  </button>
                </div>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ bits
function Card({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return (
    <section className="panel flex gap-4 p-5 text-[13.5px] leading-relaxed text-muted">
      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-line-strong text-[13px] text-ink">{n}</span>
      <div className="min-w-0 flex-1">
        <div className="mb-1 text-[15px] font-medium text-ink">{title}</div>
        {children}
      </div>
    </section>
  );
}

function SeeChip({ label, sees }: { label: string; sees: boolean }) {
  return (
    <span className={clsx("chip h-7 text-[12px]", sees ? "border-good/40 bg-good/10 text-good" : "border-bad/40 bg-bad/10 text-bad")}>
      <span className="h-1.5 w-1.5 rounded-full bg-current" />
      {label} camera {sees ? "sees the board" : "can't see it"}
    </span>
  );
}

function NumField({ label, value, onChange, step = 1 }: { label: string; value: number; onChange: (v: number) => void; step?: number }) {
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);
  return (
    <label className="space-y-1.5">
      <span className="text-[12px] text-muted">{label}</span>
      <input
        className="input num w-full" type="number" step={step} value={text}
        onChange={(e) => setText(e.target.value)}
        onBlur={() => { const v = Number(text); if (isFinite(v) && v > 0) onChange(v); else setText(String(value)); }}
      />
    </label>
  );
}

function CheckRow({ c }: { c: CalibCheck }) {
  const unit = c.unit === "mm" ? " mm" : " px";
  const tone = c.rank == null ? "text-dim" : c.rank >= 2 ? "text-good" : c.rank === 1 ? "text-warn" : "text-bad";
  return (
    <tr className="border-t border-line">
      <td className="py-2.5 pr-3">{c.name}{c.detail && <div className="text-[11.5px] text-dim">{c.detail}</div>}</td>
      <td className="num py-2.5">{c.value.toFixed(c.unit === "mm" ? 1 : 2)}{unit}</td>
      <td className="num py-2.5 text-muted">{c.limit != null ? `${c.limit}${unit}` : "--"}</td>
      <td className={clsx("py-2.5", tone)}>{c.rank == null ? "info" : c.grade}</td>
    </tr>
  );
}
