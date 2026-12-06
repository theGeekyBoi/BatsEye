import { Crosshair } from "lucide-react";
import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { fitRect, prepCanvas, safeDraw, useCanvasSize } from "../lib/canvas";
import { ALGO_LABEL, clsx, depthToT, fmtM, fmtSigma, niceTicks } from "../lib/format";
import type { Algo, Pin, Readings } from "../lib/types";

/** A box in full left-image coordinates (0..1). */
export interface Roi {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export interface Pt {
  x: number;
  y: number;
}

interface Props {
  title: ReactNode;
  meta?: ReactNode;
  right?: ReactNode;
  /** What to draw: a bitmap, or a horizontal slice of one (the left half of the stereo pair). */
  image?: { bmp: ImageBitmap; sx?: number; sw?: number };
  /** Depth blended over the live image (drawn only where depth exists, x >= crop). */
  blend?: { bmp: ImageBitmap; alpha: number };
  /** The share of the left image cut off the left of this view (depth maps), 0 for the live feed. */
  crop: number;
  /** The live feed has a strip on the left that only the left camera sees. */
  strip?: number;
  hover: Pt | null;
  readings: Readings | null;
  algos: Algo[];
  onHover: (p: Pt | null) => void;
  pins: Pin[];
  measure: [number, number] | null;
  onPin: (p: Pt, measure: boolean) => void;
  roiMode: boolean;
  roi: Roi | null;
  onRoi: (r: Roi | null) => void;
  legend?: { colormap: string[]; zMin: number; zMax: number };
  empty?: ReactNode;
  footer?: ReactNode;
}

export function ViewPanel(p: Props) {
  const { ref: boxRef, size } = useCanvasSize<HTMLDivElement>();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [drag, setDrag] = useState<Roi | null>(null);
  const bmp = p.image?.bmp;
  const sx = p.image?.sx ?? 0;
  const sw = p.image?.sw ?? bmp?.width ?? 640;
  const imgH = bmp?.height ?? 360;
  const rect = useMemo(() => fitRect(size.w, size.h, sw, imgH), [size.w, size.h, sw, imgH]);
  const c = p.crop;
  // full left-image coords <-> this view's 0..1 coords
  const toView = (x: number) => (x - c) / (1 - c);
  const toFull = (u: number) => c + u * (1 - c);

  useEffect(() => {
    const cv = canvasRef.current;
    if (!cv || !size.w) return;
    const ctx = prepCanvas(cv, size.w, size.h, size.dpr);
    if (!ctx || !bmp) return;
    const { x, y, w, h } = rect;
    safeDraw(ctx, bmp, sx, 0, sw, imgH, x, y, w, h);
    if (p.blend) {
      const s = p.strip ?? 0;
      ctx.globalAlpha = p.blend.alpha;
      safeDraw(ctx, p.blend.bmp, x + s * w, y, w * (1 - s), h);
      ctx.globalAlpha = 1;
    }
    const px = (fx: number) => x + toView(fx) * w;
    const py = (fy: number) => y + fy * h;
    const visible = (fx: number) => fx >= c - 1e-6;

    if (p.measure) {
      const a = p.pins.find((q) => q.id === p.measure![0]);
      const b = p.pins.find((q) => q.id === p.measure![1]);
      if (a && b && visible(a.x) && visible(b.x)) {
        ctx.save();
        ctx.strokeStyle = "rgba(255,255,255,0.9)";
        ctx.lineWidth = 1.5;
        ctx.setLineDash([6, 4]);
        ctx.beginPath();
        ctx.moveTo(px(a.x), py(a.y));
        ctx.lineTo(px(b.x), py(b.y));
        ctx.stroke();
        ctx.restore();
      }
    }
    for (const pin of p.pins) {
      if (!visible(pin.x)) continue;
      const cx = px(pin.x);
      const cy = py(pin.y);
      ctx.beginPath();
      ctx.arc(cx, cy, 9, 0, Math.PI * 2);
      ctx.fillStyle = "rgba(10,12,15,0.85)";
      ctx.fill();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = p.measure?.includes(pin.id) ? "#5B93FF" : "rgba(255,255,255,0.9)";
      ctx.stroke();
      ctx.fillStyle = "#fff";
      ctx.font = "600 10.5px Inter, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(String(pin.id), cx, cy + 0.5);
    }
    const roi = drag ?? p.roi;
    if (roi) {
      const x0 = Math.max(Math.min(roi.x0, roi.x1), c);
      const x1 = Math.max(roi.x0, roi.x1);
      if (x1 > x0) {
        const rx = px(x0);
        const ry = py(Math.min(roi.y0, roi.y1));
        const rw = px(x1) - rx;
        const rh = Math.abs(roi.y1 - roi.y0) * h;
        ctx.save();
        ctx.fillStyle = "rgba(91,147,255,0.14)";
        ctx.fillRect(rx, ry, rw, rh);
        ctx.strokeStyle = "#5B93FF";
        ctx.lineWidth = 1.5;
        ctx.setLineDash([5, 3]);
        ctx.strokeRect(rx, ry, rw, rh);
        ctx.restore();
      }
    }
    if (p.hover && visible(p.hover.x) && !drag) {
      const cx = px(p.hover.x);
      const cy = py(p.hover.y);
      ctx.save();
      ctx.strokeStyle = "rgba(0,0,0,0.6)";
      ctx.lineWidth = 3;
      cross(ctx, cx, cy);
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 1.25;
      cross(ctx, cx, cy);
      ctx.restore();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bmp, sx, sw, imgH, p.blend, p.strip, p.pins, p.measure, p.hover, p.roi, drag, rect, size, c]);

  const toNorm = (e: React.MouseEvent) => {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const u = (e.clientX - r.left - rect.x) / rect.w;
    const v = (e.clientY - r.top - rect.y) / rect.h;
    return { x: toFull(u), y: v, inside: u >= 0 && u <= 1 && v >= 0 && v <= 1 };
  };
  const clamp = (v: number, lo = 0) => Math.min(1, Math.max(lo, v));

  // the tooltip shows only on the panel under the mouse
  const [mine, setMine] = useState(false);
  const tip = mine && p.hover && bmp && !drag ? tooltipPos(rect, { x: toView(p.hover.x), y: p.hover.y }, size) : null;

  return (
    <div className="panel flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
      <div className="flex h-10 shrink-0 items-center justify-between gap-2 border-b border-line px-3.5">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="shrink-0 whitespace-nowrap text-[13px] font-semibold">{p.title}</span>
          {p.meta && <span className="num truncate text-[11.5px] text-dim">{p.meta}</span>}
        </div>
        {p.right}
      </div>
      <div className="relative flex min-h-0 flex-1">
        <div
          ref={boxRef}
          className={clsx("relative min-h-0 flex-1", bmp && (p.roiMode ? "cursor-crosshair" : "cursor-none"))}
          onMouseMove={(e) => {
            const n = toNorm(e);
            setMine(n.inside);
            if (drag) setDrag({ ...drag, x1: clamp(n.x, c), y1: clamp(n.y) });
            p.onHover(n.inside ? { x: n.x, y: n.y } : null);
          }}
          onMouseLeave={() => {
            setMine(false);
            p.onHover(null);
          }}
          onMouseDown={(e) => {
            const n = toNorm(e);
            if (p.roiMode && n.inside) setDrag({ x0: n.x, y0: n.y, x1: n.x, y1: n.y });
          }}
          onMouseUp={(e) => {
            const n = toNorm(e);
            if (drag) {
              const big = Math.abs(drag.x1 - drag.x0) > 0.01 && Math.abs(drag.y1 - drag.y0) > 0.01;
              if (big) p.onRoi(drag);
              else {
                // a click in box mode drops a small box centred on the point
                const hw = 0.04;
                const hh = 0.06;
                p.onRoi({ x0: clamp(n.x - hw), y0: clamp(n.y - hh), x1: clamp(n.x + hw), y1: clamp(n.y + hh) });
              }
              setDrag(null);
            } else if (!p.roiMode && n.inside && bmp) {
              p.onPin({ x: n.x, y: n.y }, e.shiftKey);
            }
          }}
        >
          <canvas ref={canvasRef} className="absolute inset-0 h-full w-full" />
          {!bmp && p.empty}
          {tip && <HoverTip pos={tip} readings={p.readings} algos={p.algos} />}
          {bmp && p.roiMode && !p.roi && !drag && (
            <div className="pointer-events-none absolute left-1/2 top-3 -translate-x-1/2 whitespace-nowrap rounded-full border border-accent/40 bg-[#0d1014]/90 px-3 py-1 text-[12px] text-accent">
              <Crosshair size={12} className="mr-1 inline" /> Drag a box around the target, or click it
            </div>
          )}
        </div>
        {bmp && p.legend && <Legend {...p.legend} rect={rect} />}
      </div>
      {p.footer && (
        <div className="flex h-7 shrink-0 items-center gap-3 border-t border-line px-3.5 text-[11px] text-dim">{p.footer}</div>
      )}
    </div>
  );
}

function HoverTip({ pos, readings, algos }: { pos: { left: number; top: number }; readings: Readings | null; algos: Algo[] }) {
  const base = "pointer-events-none absolute z-10 rounded-lg border border-line-strong bg-[#0d1014]/95 px-3 py-2 shadow-pop backdrop-blur";
  if (readings?.outside) {
    return (
      <div className={clsx(base, "w-[190px] text-[12px] leading-snug text-muted")} style={pos}>
        Only the left camera sees this spot, so it has no depth.
      </div>
    );
  }
  const primary = algos[algos.length - 1];
  const r = readings?.[primary];
  const truth = readings?.truth?.z;
  return (
    <div className={clsx(base, "min-w-[170px]")} style={pos}>
      {algos.map((a) => {
        const ra = readings?.[a];
        const big = a === primary;
        return (
          <div key={a} className={clsx("num flex items-baseline gap-2", big ? "text-[17px] font-medium" : "text-[13px] text-muted")}>
            {algos.length > 1 && <span className="w-10 text-[10.5px] font-semibold uppercase text-dim">{ALGO_LABEL[a]}</span>}
            <span className={clsx(ra?.estimated && "text-muted")}>{fmtM(ra?.z)}</span>
            <span className="text-[11.5px] text-muted">{fmtSigma(ra?.sigma)}</span>
          </div>
        );
      })}
      <div className="num mt-1 space-y-0.5 text-[11px] text-muted">
        <div>distance from cameras {fmtM(r?.range)}</div>
        {r?.estimated ? (
          <div className="text-warn">estimate: surface too plain to match</div>
        ) : (
          r && <div>measured {Math.round((r.valid_frac ?? 0) * 100)}% of area</div>
        )}
        {truth != null && <div className="text-good">truth {fmtM(truth, 3)}</div>}
      </div>
    </div>
  );
}

function cross(ctx: CanvasRenderingContext2D, x: number, y: number) {
  const g = 4;
  const L = 11;
  ctx.beginPath();
  ctx.moveTo(x - L, y);
  ctx.lineTo(x - g, y);
  ctx.moveTo(x + g, y);
  ctx.lineTo(x + L, y);
  ctx.moveTo(x, y - L);
  ctx.lineTo(x, y - g);
  ctx.moveTo(x, y + g);
  ctx.lineTo(x, y + L);
  ctx.stroke();
}

function tooltipPos(rect: { x: number; y: number; w: number; h: number }, hover: Pt, size: { w: number; h: number }) {
  const cx = rect.x + hover.x * rect.w;
  const cy = rect.y + hover.y * rect.h;
  const W = 200;
  const H = 104;
  let left = cx + 16;
  let top = cy + 16;
  if (left + W > size.w - 4) left = cx - W - 16;
  if (top + H > size.h - 4) top = cy - H - 16;
  return { left: Math.max(4, left), top: Math.max(4, top) };
}

function Legend({ colormap, zMin, zMax, rect }: { colormap: string[]; zMin: number; zMax: number; rect: { y: number; h: number } }) {
  const stops = useMemo(() => {
    if (!colormap.length) return "transparent";
    const n = 24;
    const cs = Array.from({ length: n }, (_, i) => colormap[Math.round(((n - 1 - i) / (n - 1)) * 255)]);
    return `linear-gradient(to bottom, ${cs.join(",")})`;
  }, [colormap]);
  const ticks = niceTicks(zMin, zMax);
  const top = Math.max(rect.y, 8);
  const h = Math.max(rect.h, 40);
  return (
    <div className="relative w-[58px] shrink-0">
      <div className="absolute left-1.5 w-2 rounded-sm ring-1 ring-white/10" style={{ top, height: h, background: stops }} />
      {ticks.map((z) => {
        const t = depthToT(z, zMin, zMax);
        return (
          <div key={z} className="num absolute left-[14px] flex items-center gap-1 whitespace-nowrap text-[10px] text-muted" style={{ top: top + (1 - t) * h - 7 }}>
            <span className="h-px w-1.5 bg-line-strong" />
            {z < 1 ? z.toFixed(z === 0.75 ? 2 : 1) : z} m
          </div>
        );
      })}
    </div>
  );
}
