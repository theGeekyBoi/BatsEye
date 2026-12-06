import { AlertTriangle, CheckCircle2, Info, Loader2, ScanLine, X, XCircle } from "lucide-react";
import type { ReactNode } from "react";
import { clsx } from "../lib/format";
import type { Toast } from "../lib/types";
import { Kbd } from "./ui";

export function Toasts({ toasts }: { toasts: Toast[] }) {
  const icon = { info: Info, success: CheckCircle2, warning: AlertTriangle, error: XCircle };
  const tone = { info: "text-accent", success: "text-good", warning: "text-warn", error: "text-bad" };
  return (
    <div className="pointer-events-none fixed bottom-24 right-5 z-50 flex w-[360px] flex-col gap-2">
      {toasts.map((t) => {
        const I = icon[t.level];
        return (
          <div key={t.id} className="pointer-events-auto flex items-start gap-2.5 rounded-xl border border-line-strong bg-raised/95 px-3.5 py-2.5 text-[13px] shadow-pop backdrop-blur animate-[in_.18s_ease-out]">
            <I size={16} className={clsx("mt-px shrink-0", tone[t.level])} />
            <span className="leading-snug">{t.message}</span>
          </div>
        );
      })}
    </div>
  );
}

export function EmptyState({ icon, title, children, actions }: { icon?: ReactNode; title: string; children?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="absolute inset-0 flex items-center justify-center p-6">
      <div className="max-w-sm text-center">
        <div className="mx-auto mb-3 flex h-10 w-10 items-center justify-center rounded-full border border-line-strong bg-raised text-muted">
          {icon ?? <ScanLine size={18} />}
        </div>
        <div className="text-[15px] font-medium">{title}</div>
        {children && <div className="mt-1.5 text-[12.5px] leading-relaxed text-muted">{children}</div>}
        {actions && <div className="mt-4 flex justify-center gap-2">{actions}</div>}
      </div>
    </div>
  );
}

export function Waiting({ label }: { label: string }) {
  return (
    <div className="absolute inset-0 flex items-center justify-center gap-2 text-[13px] text-muted">
      <Loader2 size={16} className="animate-spin" /> {label}
    </div>
  );
}

export function HelpOverlay({ onClose }: { onClose: () => void }) {
  const rows: [string, string][] = [
    ["1 / 2 / 3", "BM, SGBM, Compare"],
    ["C", "Toggle Compare"],
    ["O", "Depth overlay on the left image"],
    ["G", "Rectification guide lines"],
    ["Space", "Pause / resume"],
    ["R", "Start / stop recording"],
    ["S", "Snapshot"],
    ["E", "Evaluation panel"],
    ["K", "Calibration wizard"],
    [",", "Show / hide settings"],
    ["Click", "Pin a point"],
    ["Shift + click", "Pin and measure between two points"],
    ["Esc", "Clear pins / close panels"],
  ];
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm" onClick={onClose}>
      <div className="panel w-[420px] p-6 shadow-pop" onClick={(e) => e.stopPropagation()}>
        <div className="mb-4 flex items-center justify-between">
          <span className="text-[15px] font-semibold">Keyboard shortcuts</span>
          <button className="btn btn-ghost btn-icon" onClick={onClose}><X size={15} /></button>
        </div>
        <div className="space-y-2">
          {rows.map(([k, v]) => (
            <div key={k} className="flex items-center justify-between text-[13px]">
              <span className="text-muted">{v}</span>
              <span className="flex gap-1">{k.split(" / ").map((x) => <Kbd key={x}>{x}</Kbd>)}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
