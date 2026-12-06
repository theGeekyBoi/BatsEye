import { Camera, Check, Circle, Download, Gauge, Target, Trash2, X } from "lucide-react";
import { useState } from "react";
import { clsx } from "../lib/format";
import type { AppState, FrameHeader, Trial } from "../lib/types";
import type { Roi } from "./ViewPanel";
import { Segmented } from "./ui";

const LIGHTING = ["bright", "normal", "dim"] as const;
const SURFACES = ["textured", "plain", "glossy"] as const;

export function ExperimentsPanel({
  state, header, roi, setRoi, send,
}: {
  state: AppState;
  header: FrameHeader | null;
  roi: Roi | null;
  setRoi: (r: Roi | null) => void;
  send: (m: Record<string, unknown>) => void;
}) {
  const [trueM, setTrueM] = useState("1.00");
  const [lighting, setLighting] = useState<(typeof LIGHTING)[number]>("normal");
  const [surface, setSurface] = useState<(typeof SURFACES)[number]>("textured");
  const [frames, setFrames] = useState(60);
  const ev = header?.eval;
  const busy = !!ev?.active;
  const bench = state.bench;
  const trials = [...state.trials].reverse();
  const targets = state.source.targets;
  const dist = Number(trueM);

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      {/* checklist */}
      <Section title="Report data" icon={<Check size={13} />}>
        <ul className="space-y-1.5">
          {state.checklist.map((c) => (
            <li key={c.id} className="flex gap-2 text-[12px] leading-snug">
              {c.done ? <Check size={14} className="mt-px shrink-0 text-good" /> : <Circle size={13} className="mt-0.5 shrink-0 text-dim" />}
              <span className="min-w-0">
                <span className={c.done ? "text-ink" : "text-muted"}>{c.label}</span>
                <span className="block truncate text-[11px] text-dim" title={c.detail}>{c.detail}</span>
              </span>
            </li>
          ))}
        </ul>
      </Section>

      {/* trial */}
      <Section title="1 · Accuracy & reliability trial" icon={<Target size={13} />}>
        <p className="text-[12px] leading-snug text-dim">
          Put the target at a tape-measured distance from the camera bar, mark it on the live feed or a depth map, set the
          conditions and capture. BM and SGBM are measured on the same frames.
        </p>
        {targets && (
          <div className="flex flex-wrap gap-1.5">
            {targets.map((t) => (
              <button key={t.name} className="chip h-6 border-line-strong text-[11px] text-muted hover:text-ink"
                onClick={() => setTrueM(t.z.toFixed(2))}>
                {t.name} · {t.z} m
              </button>
            ))}
          </div>
        )}
        <div className="grid grid-cols-2 gap-2">
          <label className="space-y-1">
            <span className="text-[11.5px] text-muted">True distance (m)</span>
            <input className="input num w-full" inputMode="decimal" value={trueM} onChange={(e) => setTrueM(e.target.value)} />
          </label>
          <label className="space-y-1">
            <span className="text-[11.5px] text-muted">Frames</span>
            <select className="input num w-full" value={frames} onChange={(e) => setFrames(Number(e.target.value))}>
              {[30, 60, 120].map((n) => <option key={n} value={n}>{n} frames</option>)}
            </select>
          </label>
        </div>
        <div className="space-y-1">
          <span className="text-[11.5px] text-muted">Lighting</span>
          <Segmented full value={lighting} onChange={setLighting} options={LIGHTING.map((v) => ({ value: v, label: cap(v) }))} />
        </div>
        <div className="space-y-1">
          <span className="text-[11.5px] text-muted">Target surface</span>
          <Segmented full value={surface} onChange={setSurface} options={SURFACES.map((v) => ({ value: v, label: cap(v) }))} />
        </div>
        <div className="flex items-center justify-between rounded-lg border border-line bg-raised px-3 py-2 text-[12px]">
          {roi ? (
            <>
              <span className="flex items-center gap-1.5 text-good"><Check size={13} /> Target marked</span>
              <button className="text-muted hover:text-ink" onClick={() => setRoi(null)}>Clear</button>
            </>
          ) : (
            <span className="text-muted">Drag a box around the target on the live feed or a depth map</span>
          )}
        </div>
        <button
          className="btn btn-primary w-full justify-center"
          disabled={!roi || busy || !(dist > 0) || bench.active}
          onClick={() => send({
            type: "eval", action: "capture", true_m: dist, lighting, surface, frames,
            roi: roi && [Math.min(roi.x0, roi.x1), Math.min(roi.y0, roi.y1), Math.max(roi.x0, roi.x1), Math.max(roi.y0, roi.y1)],
          })}
        >
          {busy ? `Capturing ${ev?.collected}/${ev?.frames}` : !roi ? "Mark the target first" : `Capture trial at ${dist > 0 ? dist.toFixed(2) : "?"} m`}
        </button>
        {busy && <Progress v={(ev?.collected ?? 0) / (ev?.frames ?? 1)} />}
        {trials.length > 0 && <TrialTable trials={trials} send={send} />}
      </Section>

      {/* speed */}
      <Section title="2 · Speed test" icon={<Gauge size={13} />}>
        <p className="text-[12px] leading-snug text-dim">
          Times BM and SGBM with each filter added in turn, on the live frames. Takes about 20 s; keep the scene still.
        </p>
        <button className="btn w-full justify-center" disabled={bench.active || busy} onClick={() => send({ type: "eval", action: "bench" })}>
          {bench.active ? `Running ${bench.label} (${(bench.step ?? 0) + 1}/${bench.steps})` : state.speed.length ? "Run again" : "Run speed test"}
        </button>
        {bench.active && <Progress v={(bench.step ?? 0) / (bench.steps ?? 1)} />}
        {state.speed.length > 0 && (
          <table className="w-full text-[11.5px]">
            <thead className="text-left text-[10px] uppercase tracking-[0.06em] text-dim">
              <tr>
                <th className="py-1 font-medium">Filters</th>
                <th className="py-1 text-right font-medium">BM ms</th>
                <th className="py-1 text-right font-medium">SGBM ms</th>
              </tr>
            </thead>
            <tbody className="num">
              {[...new Set(state.speed.map((r) => r.config))].map((cfg) => {
                const v = (a: string) => state.speed.find((r) => r.config === cfg && r.algo === a);
                return (
                  <tr key={cfg} className="border-t border-line">
                    <td className="py-1 font-sans text-muted">{cfg}</td>
                    <td className="py-1 text-right">{Number(v("bm")?.ms_mean ?? NaN).toFixed(1)}</td>
                    <td className="py-1 text-right">{Number(v("sgbm")?.ms_mean ?? NaN).toFixed(1)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </Section>

      {/* figures */}
      <Section title="3 · Figures" icon={<Camera size={13} />}>
        <p className="text-[12px] leading-snug text-dim">
          Saves the raw and rectified pair, both depth maps and each filtering stage, plus ready-made comparison figures.
          Point the cameras at an interesting scene first.
        </p>
        <button className="btn w-full justify-center" disabled={state.figures_busy || bench.active}
          onClick={() => send({ type: "eval", action: "figures" })}>
          {state.figures_busy ? "Saving figures..." : "Capture figure set"}
        </button>
        {state.figures.length > 0 && (
          <p className="num text-[11px] text-dim">Latest: data/figures/{state.figures[0]} ({state.figures.length} total)</p>
        )}
      </Section>

      <div className="space-y-2 p-4">
        <a className="btn btn-primary w-full justify-center" href="/api/report.zip">
          <Download size={14} /> Download report pack (.zip)
        </a>
        <p className="text-[11px] leading-snug text-dim">
          Charts, tables (results.md), CSVs, trial images, figures and the calibration summary, ready for the report.
        </p>
      </div>
    </div>
  );
}

function TrialTable({ trials, send }: { trials: Trial[]; send: (m: Record<string, unknown>) => void }) {
  const err = (v?: number) => (v == null || !isFinite(v) ? "--" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);
  const tone = (v?: number) => (v == null || !isFinite(v) ? "" : Math.abs(v) < 2 ? "text-good" : Math.abs(v) < 5 ? "text-warn" : "text-bad");
  return (
    <div className="-mx-1">
      <table className="w-full text-[11.5px]">
        <thead className="text-left text-[10px] uppercase tracking-[0.06em] text-dim">
          <tr>
            <th className="px-1 py-1 font-medium">True</th>
            <th className="px-1 py-1 font-medium">Condition</th>
            <th className="px-1 py-1 text-right font-medium">BM</th>
            <th className="px-1 py-1 text-right font-medium">SGBM</th>
            <th className="w-5" />
          </tr>
        </thead>
        <tbody className="num">
          {trials.map((t) => (
            <tr key={t.trial_id} className="group border-t border-line"
              title={`BM mean ${t.bm?.mean_m?.toFixed(3)} m, std ${((t.bm?.std_m ?? NaN) * 1000).toFixed(1)} mm · SGBM mean ${t.sgbm?.mean_m?.toFixed(3)} m, std ${((t.sgbm?.std_m ?? NaN) * 1000).toFixed(1)} mm`}>
              <td className="px-1 py-1">{t.true_m.toFixed(2)}</td>
              <td className="truncate px-1 py-1 font-sans text-muted">{t.lighting || "normal"} · {t.surface || "textured"}</td>
              <td className={clsx("px-1 py-1 text-right", tone(t.bm?.error_pct))}>{err(t.bm?.error_pct)}</td>
              <td className={clsx("px-1 py-1 text-right", tone(t.sgbm?.error_pct))}>{err(t.sgbm?.error_pct)}</td>
              <td className="px-1 text-right">
                <button className="text-dim opacity-0 hover:text-bad group-hover:opacity-100" title="Delete this trial"
                  onClick={() => send({ type: "eval", action: "delete", trial_id: t.trial_id })}>
                  <X size={12} />
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="mt-2 flex gap-1.5">
        <a className="btn h-7 flex-1 justify-center text-[12px]" href="/api/eval.csv"><Download size={13} /> Trials CSV</a>
        <button className="btn h-7 text-[12px]" onClick={() => { if (confirm("Archive all trials and start a new table?")) send({ type: "eval", action: "clear" }); }}>
          <Trash2 size={13} /> Clear
        </button>
      </div>
    </div>
  );
}

function Section({ title, icon, children }: { title: string; icon: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="space-y-2.5 border-b border-line p-4">
      <h3 className="flex items-center gap-1.5 text-[12px] font-semibold uppercase tracking-[0.06em] text-muted">
        <span className="text-accent">{icon}</span> {title}
      </h3>
      {children}
    </section>
  );
}

function Progress({ v }: { v: number }) {
  return (
    <div className="h-1 overflow-hidden rounded-full bg-raised">
      <div className="h-full bg-accent transition-all" style={{ width: `${Math.min(100, v * 100)}%` }} />
    </div>
  );
}

const cap = (s: string) => s[0].toUpperCase() + s.slice(1);
