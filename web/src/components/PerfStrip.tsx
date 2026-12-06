import { useEffect, useRef } from "react";
import { prepCanvas, useCanvasSize } from "../lib/canvas";
import { ALGO_LABEL, clsx, fmtMs, fmtPct } from "../lib/format";
import type { Algo, FrameHeader, Health } from "../lib/types";
import { Stat, Tip } from "./ui";

const STAGES = [
  { key: "rectify", label: "Rectify", color: "#7C8BA1" },
  { key: "match", label: "Match", color: "#5B93FF" },
  { key: "filter", label: "Filter", color: "#A78BFA" },
  { key: "depth", label: "Depth + color", color: "#3DD68C" },
  { key: "encode", label: "Encode", color: "#F5B94A" },
];

export function PerfStrip({ header, algos, history }: { header: FrameHeader | null; algos: Algo[]; history: number[] }) {
  const t = header?.timings ?? {};
  const get = (k: string, a: Algo) => (t[k]?.p50 ?? t[`${k}_${a}`]?.p50 ?? 0);
  const rows = algos.map((a) => ({ algo: a, parts: STAGES.map((s) => ({ ...s, ms: get(s.key, a) })) }));
  const budget = 33.3;
  const scale = Math.max(budget * 1.5, ...rows.map((r) => r.parts.reduce((s, p) => s + p.ms, 0))) * 1.05;
  const gt = algos.map((a) => header?.gt?.[a]?.median_rel_err).find((v) => v != null);

  return (
    <div className="panel flex h-[76px] shrink-0 items-center gap-6 px-5">
      <div className="flex shrink-0 gap-5">
        <Stat label="Depth fps" value={header ? header.fps.toFixed(1) : "--"} tone={!header ? undefined : header.fps >= 24 ? "good" : header.fps >= 12 ? "warn" : "bad"} />
        <Stat label="Latency" value={fmtMs(header?.latency_ms)} unit="ms" />
        <Stat label="Valid" value={fmtPct(algos.map((a) => header?.valid?.[a]).find((v) => v != null))} />
        {gt != null && <Stat label="Error vs truth" value={fmtPct(gt, 1)} tone={gt < 0.02 ? "good" : "warn"} />}
      </div>

      <div className="min-w-0 flex-1 space-y-1.5">
        {rows.map((r) => {
          const total = r.parts.reduce((s, p) => s + p.ms, 0);
          return (
            <div key={r.algo} className="flex items-center gap-2.5">
              <span className="w-10 shrink-0 text-[11px] font-medium text-muted">{ALGO_LABEL[r.algo]}</span>
              <div className="relative h-3 flex-1 overflow-hidden rounded-[3px] bg-raised">
                <div className="flex h-full">
                  {r.parts.map((p) => (
                    <Tip key={p.key} content={`${p.label}: ${fmtMs(p.ms)} ms (median)`}>
                      <div style={{ width: `${(p.ms / scale) * 100}%`, background: p.color }} className="h-full border-r border-bg/60 last:border-0" />
                    </Tip>
                  ))}
                </div>
                <div className="absolute inset-y-0 border-l border-dashed border-white/40" style={{ left: `${(budget / scale) * 100}%` }} />
              </div>
              <span className="num w-14 shrink-0 text-right text-[11px] text-ink">{fmtMs(total)} ms</span>
            </div>
          );
        })}
        <div className="flex items-center gap-3 text-[10.5px] text-dim">
          {STAGES.map((s) => (
            <span key={s.key} className="flex items-center gap-1">
              <span className="h-2 w-2 rounded-sm" style={{ background: s.color }} /> {s.label}
            </span>
          ))}
          <span className="flex items-center gap-1"><span className="h-2.5 border-l border-dashed border-white/50" /> 30 fps budget</span>
        </div>
      </div>

      <Sparkline history={history} />
      <HealthChip health={header?.health} />
    </div>
  );
}

function Sparkline({ history }: { history: number[] }) {
  const { ref, size } = useCanvasSize<HTMLDivElement>();
  const c = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    if (!c.current || !size.w) return;
    const ctx = prepCanvas(c.current, size.w, size.h, size.dpr);
    if (!ctx || history.length < 2) return;
    const max = Math.max(35, ...history) * 1.1;
    const n = 120;
    const dx = size.w / (n - 1);
    const off = n - history.length;
    ctx.beginPath();
    history.forEach((v, i) => {
      const x = (off + i) * dx;
      const y = size.h - (v / max) * size.h;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.strokeStyle = "#5B93FF";
    ctx.lineWidth = 1.5;
    ctx.stroke();
    const y30 = size.h - (30 / max) * size.h;
    ctx.setLineDash([3, 3]);
    ctx.strokeStyle = "rgba(255,255,255,0.18)";
    ctx.beginPath();
    ctx.moveTo(0, y30);
    ctx.lineTo(size.w, y30);
    ctx.stroke();
  });
  return (
    <div className="flex shrink-0 flex-col gap-1">
      <span className="text-[10.5px] uppercase tracking-[0.08em] text-dim">fps, last 120 frames</span>
      <div ref={ref} className="relative h-8 w-36">
        <canvas ref={c} className="absolute inset-0 h-full w-full" />
      </div>
    </div>
  );
}

function HealthChip({ health }: { health?: Health }) {
  const s = health?.status ?? "unknown";
  const map = {
    ok: { label: "Aligned", cls: "border-good/30 text-good" },
    misaligned: { label: "Misaligned", cls: "border-bad/40 text-bad" },
    swapped: { label: "Swapped", cls: "border-warn/40 text-warn" },
    low_texture: { label: "Low texture", cls: "border-line-strong text-muted" },
    unknown: { label: "Checking", cls: "border-line-strong text-muted" },
  } as const;
  const m = map[s] ?? map.unknown;
  return (
    <Tip content={<>{health?.message ?? "Alignment is checked once a second from feature matches."}{health?.median_dy_px != null && <> Row offset {health.median_dy_px.toFixed(2)} px.</>}</>}>
      <span className={clsx("chip shrink-0 cursor-help", m.cls)}>
        <span className="h-1.5 w-1.5 rounded-full bg-current" /> {m.label}
      </span>
    </Tip>
  );
}
