import { ArrowLeftRight, Check, Loader2, RefreshCw, VideoOff, X } from "lucide-react";
import { useEffect, useState } from "react";
import { clsx } from "../lib/format";
import type { AppState, ProbedCamera } from "../lib/types";

/** Thumbnails of every connected camera; click to assign left and right. */
export function CameraPicker({
  state, probed, send, onClose,
}: {
  state: AppState;
  probed: ProbedCamera[] | null;
  send: (m: Record<string, unknown>) => void;
  onClose: () => void;
}) {
  const cfg = state.config.camera;
  const [left, setLeft] = useState<number | null>(cfg.left_index);
  const [right, setRight] = useState<number | null>(cfg.right_index);
  const [scanning, setScanning] = useState(true);

  const scan = () => {
    setScanning(true);
    send({ type: "camera", action: "probe" });
  };
  useEffect(scan, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (probed) setScanning(false);
  }, [probed]);

  // If the saved pair isn't usable, preselect the first two cameras with a picture.
  useEffect(() => {
    if (!probed) return;
    const good = probed.filter((c) => !c.black && !c.virtual).map((c) => c.index);
    const ok = (i: number | null) => i != null && good.includes(i);
    if (!ok(left) || !ok(right) || left === right) {
      setLeft(good[0] ?? null);
      setRight(good[1] ?? null);
    }
  }, [probed]); // eslint-disable-line react-hooks/exhaustive-deps

  const assign = (index: number, side: "left" | "right") => {
    if (side === "left") {
      if (right === index) setRight(left);
      setLeft(index);
    } else {
      if (left === index) setLeft(right);
      setRight(index);
    }
  };
  const apply = () => {
    if (left == null || right == null) return;
    send({ type: "settings", patch: { camera: { left_index: left, right_index: right, swap_lr: false } } });
    if (state.source.kind !== "live") send({ type: "source", kind: "live" });
    onClose();
  };
  const list = probed ?? [];
  const usable = list.filter((c) => !c.black && !c.virtual).length;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 p-6 backdrop-blur-sm" onClick={onClose}>
      <div className="panel flex max-h-full w-[880px] max-w-full flex-col shadow-pop" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-3 border-b border-line px-6 py-4">
          <div>
            <div className="text-[16px] font-semibold">Choose cameras</div>
            <div className="text-[12.5px] text-muted">
              Pick the two webcams on your stereo bar. Left and right are as seen from behind the cameras, looking out.
            </div>
          </div>
          <button className="btn btn-ghost btn-icon ml-auto" onClick={onClose}><X size={16} /></button>
        </div>

        <div className="min-h-[260px] overflow-y-auto p-6">
          {scanning ? (
            <div className="flex h-[220px] flex-col items-center justify-center gap-2 text-[13px] text-muted">
              <Loader2 size={20} className="animate-spin" />
              Looking for cameras. This takes a few seconds.
            </div>
          ) : list.length === 0 ? (
            <div className="flex h-[220px] flex-col items-center justify-center gap-2 text-center text-[13px] text-muted">
              <VideoOff size={20} />
              No cameras found. Check the USB cables, and close any other app using the webcams.
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-4 md:grid-cols-3">
              {list.map((c) => {
                const role = c.index === left ? "left" : c.index === right ? "right" : null;
                return (
                  <div key={c.index} className={clsx("overflow-hidden rounded-xl border",
                    role ? "border-accent/70 ring-2 ring-accent/20" : "border-line", c.black && "opacity-60")}>
                    <div className="relative aspect-video bg-bg">
                      {c.thumb && <img src={c.thumb} className="h-full w-full object-cover" alt={`Camera ${c.index}`} />}
                      {c.black && (
                        <div className="absolute inset-0 flex flex-col items-center justify-center gap-1 px-4 text-center text-[11.5px] text-muted">
                          <VideoOff size={16} />
                          {c.virtual
                            ? "Virtual camera. Skipped: it re-publishes a real webcam and can take one over while running."
                            : c.busy
                              ? "Couldn't open. Another app (NVIDIA Broadcast, Zoom, Teams, Camera) may be using it."
                              : "No picture. Usually the laptop's IR face-login sensor or a closed privacy shutter."}
                        </div>
                      )}
                      {role && (
                        <span className="absolute left-2 top-2 rounded-md bg-accent px-2 py-0.5 text-[11px] font-semibold text-[#06101f]">
                          {role === "left" ? "LEFT" : "RIGHT"}
                        </span>
                      )}
                    </div>
                    <div className="flex items-center gap-2 px-3 py-2.5">
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-[13px] font-medium" title={c.name}>{c.name || `Camera ${c.index}`}</div>
                        <div className="num text-[11px] text-dim">
                          #{c.index}{c.width ? ` · ${c.width}×${c.height}` : ""}{c.virtual ? " · virtual" : ""}
                        </div>
                      </div>
                      <button disabled={c.black || c.virtual} onClick={() => assign(c.index, "left")}
                        className={clsx("btn h-7 px-2.5 text-[12px]", role === "left" && "border-accent/60 bg-accent/15 text-accent")}>Left</button>
                      <button disabled={c.black || c.virtual} onClick={() => assign(c.index, "right")}
                        className={clsx("btn h-7 px-2.5 text-[12px]", role === "right" && "border-accent/60 bg-accent/15 text-accent")}>Right</button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <div className="flex items-center gap-2 border-t border-line px-6 py-4">
          <button className="btn" onClick={scan} disabled={scanning}><RefreshCw size={14} /> Scan again</button>
          <button className="btn" disabled={left == null || right == null} onClick={() => { const l = left; setLeft(right); setRight(l); }}>
            <ArrowLeftRight size={14} /> Swap
          </button>
          <span className="ml-2 text-[12px] text-dim">
            {!scanning && list.length > 0 && `${usable} of ${list.length} cameras have a picture. Not sure which is left? Swap is checked automatically once calibrated.`}
          </span>
          <button className="btn btn-primary ml-auto" disabled={left == null || right == null || left === right} onClick={apply}>
            <Check size={14} /> Use cameras {left ?? "-"} and {right ?? "-"}
          </button>
        </div>
      </div>
    </div>
  );
}
