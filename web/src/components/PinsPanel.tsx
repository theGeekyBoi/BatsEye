import { MapPin, Ruler, Trash2, X } from "lucide-react";
import { ALGO_LABEL, clsx, dist3, fmtM, fmtSigma } from "../lib/format";
import type { Algo, Pin, Readings } from "../lib/types";

export function PinsPanel({
  pins, readings, algos, measure, setMeasure, onRemove, onClear, bare,
}: {
  pins: Pin[];
  readings: Map<number, Readings>;
  algos: Algo[];
  measure: [number, number] | null;
  setMeasure: (m: [number, number] | null) => void;
  onRemove: (id: number) => void;
  onClear: () => void;
  bare?: boolean;
}) {
  const primary = algos[algos.length - 1];
  let measured: { algo: Algo; d: number | null }[] = [];
  if (measure) {
    const ra = readings.get(measure[0]);
    const rb = readings.get(measure[1]);
    measured = algos.map((a) => ({ algo: a, d: ra?.[a] && rb?.[a] ? dist3(ra[a]!, rb[a]!) : null }));
  }
  // Clicking a pin's badge measures between it and the most recent other pin.
  const toggleMeasure = (id: number) => {
    if (measure?.includes(id)) return setMeasure(null);
    const other = measure ? measure[1] : [...pins].reverse().find((p) => p.id !== id)?.id;
    if (other != null && other !== id) setMeasure([other, id]);
  };

  return (
    <div className={clsx("flex min-h-0 flex-1 flex-col overflow-hidden", !bare && "panel")}>
      <div className="flex h-10 shrink-0 items-center justify-between border-b border-line px-4">
        <span className="text-[12px] font-semibold uppercase tracking-[0.06em] text-muted">Pinned points</span>
        {pins.length > 0 && (
          <button onClick={onClear} className="btn btn-ghost h-7 px-2 text-[12px] text-muted">
            <Trash2 size={13} /> Clear
          </button>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-2 py-2">
        {pins.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center gap-2 px-6 text-center text-[12px] text-dim">
            <MapPin size={18} className="text-line-strong" />
            Click the live feed or a depth map to pin up to 5 points. Shift-click two to measure between them.
          </div>
        ) : (
          <ul className="space-y-1">
            {pins.map((p) => {
              const r = readings.get(p.id);
              const sel = measure?.includes(p.id);
              return (
                <li key={p.id} className={clsx("group flex items-center gap-3 rounded-lg px-2 py-1.5", sel ? "bg-accent/10" : "hover:bg-raised")}>
                  <button
                    onClick={() => toggleMeasure(p.id)}
                    title="Use for measuring"
                    className={clsx("flex h-6 w-6 shrink-0 items-center justify-center rounded-full border text-[11px] font-semibold",
                      sel ? "border-accent text-accent" : "border-line-strong text-ink")}
                  >
                    {p.id}
                  </button>
                  <div className="min-w-0 flex-1">
                    <div className="num text-[13.5px]">
                      {r?.[primary]?.z != null ? (
                        <>{fmtM(r[primary]!.z)} <span className="text-[11px] text-muted">{fmtSigma(r[primary]!.sigma)}</span></>
                      ) : (
                        <span className="font-sans text-[12.5px] text-dim">
                          {r?.outside ? "Only the left camera sees this point" : r ? "No depth at this point" : "Measuring"}
                        </span>
                      )}
                    </div>
                    {algos.length > 1 && (
                      <div className="num text-[11px] text-dim">{ALGO_LABEL[algos[0]]} {fmtM(r?.[algos[0]]?.z)}</div>
                    )}
                    {r?.truth && <div className="num text-[11px] text-good">truth {fmtM(r.truth.z, 3)}</div>}
                  </div>
                  <button onClick={() => onRemove(p.id)} className="opacity-0 transition-opacity group-hover:opacity-100">
                    <X size={14} className="text-dim hover:text-ink" />
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>
      {measure && (
        <div className="shrink-0 border-t border-line px-4 py-2.5">
          <div className="flex items-center gap-2 text-[11px] text-muted">
            <Ruler size={13} /> Distance {measure[0]} to {measure[1]}
          </div>
          <div className="mt-0.5 flex items-baseline gap-3">
            {measured.map((m) => (
              <span key={m.algo} className={clsx("num", m.algo === primary ? "text-[17px]" : "text-[12px] text-dim")}>
                {fmtM(m.d, 3)}
                {measured.length > 1 && <span className="ml-1 text-[10.5px] text-dim">{ALGO_LABEL[m.algo]}</span>}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
