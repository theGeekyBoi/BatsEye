import { Rows3 } from "lucide-react";
import { useEffect, useMemo, useRef } from "react";
import { fitRect, prepCanvas, safeDraw, useCanvasSize } from "../lib/canvas";
import { clsx, fmtMs } from "../lib/format";
import type { SourceInfo } from "../lib/types";
import { Tip } from "./ui";

export function StereoPanel({
  bitmap, rectified, guides, onToggleGuides, skewMs, source,
}: {
  bitmap?: ImageBitmap;
  rectified: boolean;
  guides: boolean;
  onToggleGuides: () => void;
  skewMs?: number;
  source?: SourceInfo;
}) {
  const { ref, size } = useCanvasSize<HTMLDivElement>();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const rect = useMemo(
    () => fitRect(size.w, size.h, bitmap?.width ?? 960, bitmap?.height ?? 270),
    [size.w, size.h, bitmap?.width, bitmap?.height],
  );

  useEffect(() => {
    const c = canvasRef.current;
    if (!c || !size.w) return;
    const ctx = prepCanvas(c, size.w, size.h, size.dpr);
    if (!ctx || !bitmap) return;
    const { x, y, w, h } = rect;
    safeDraw(ctx, bitmap, x, y, w, h);
    // seam between the two views
    ctx.fillStyle = "#0A0C0F";
    ctx.fillRect(x + w / 2 - 1, y, 2, h);
    if (guides) {
      ctx.save();
      ctx.strokeStyle = "rgba(91,147,255,0.75)";
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 4]);
      const n = 7;
      for (let i = 1; i < n; i++) {
        const yy = Math.round(y + (i * h) / n) + 0.5;
        ctx.beginPath();
        ctx.moveTo(x, yy);
        ctx.lineTo(x + w, yy);
        ctx.stroke();
      }
      ctx.restore();
    }
    for (const [label, lx] of [["L", x + 8], ["R", x + w / 2 + 8]] as const) {
      ctx.fillStyle = "rgba(10,12,15,0.75)";
      ctx.beginPath();
      ctx.roundRect(lx, y + 8, 22, 18, 5);
      ctx.fill();
      ctx.fillStyle = "#E7EAEF";
      ctx.font = "600 11px Inter, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(label, lx + 11, y + 17.5);
    }
  }, [bitmap, guides, rect, size]);

  const cams = source?.cameras;
  return (
    <div className="panel flex min-h-0 flex-col overflow-hidden">
      <div className="flex h-11 shrink-0 items-center justify-between border-b border-line px-4">
        <div className="flex items-center gap-2.5">
          <span className="text-[13px] font-semibold">Stereo view</span>
          <span className={clsx("chip h-5 px-2 text-[10.5px]", rectified ? "border-good/30 text-good" : "border-warn/40 text-warn")}>
            {rectified ? "Rectified" : "Raw"}
          </span>
        </div>
        <Tip content="Horizontal guides: after rectification, the same point sits on the same row in both images (G)">
          <button onClick={onToggleGuides} className={clsx("btn btn-ghost h-7 px-2 text-[12px]", guides && "text-accent")}>
            <Rows3 size={14} /> Guides
          </button>
        </Tip>
      </div>
      <div ref={ref} className="relative min-h-0 flex-1">
        <canvas ref={canvasRef} className="absolute inset-0 h-full w-full" />
      </div>
      <div className="num flex h-7 shrink-0 items-center gap-4 border-t border-line px-4 text-[11px] text-dim">
        {cams ? (
          cams.map((c) => (
            <span key={c.label} className={clsx((!c.opened || c.black) && "text-bad")}>
              {c.label === "left" ? "L" : "R"} {c.name ? c.name.slice(0, 22) : `cam ${c.index}`} ·{" "}
              {!c.opened ? "not open" : c.black ? "no picture" : `${c.width}×${c.height} ${c.fourcc} ${fmtMs(c.fps)} fps`}
            </span>
          ))
        ) : (
          <span>{source?.kind === "synthetic" ? "Synthetic scene · ground truth available" : source?.kind === "replay" ? `Replay · ${source.name}` : ""}</span>
        )}
        {source?.note && <span className="truncate text-warn" title={source.note}>{source.note}</span>}
        {skewMs != null && source?.kind === "live" && (
          <span className={clsx("ml-auto", skewMs > 16 && "text-warn")}>pair gap {fmtMs(skewMs)} ms</span>
        )}
      </div>
    </div>
  );
}
