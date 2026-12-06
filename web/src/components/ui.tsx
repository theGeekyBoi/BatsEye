import * as RSlider from "@radix-ui/react-slider";
import * as RSwitch from "@radix-ui/react-switch";
import * as RTooltip from "@radix-ui/react-tooltip";
import { ChevronDown, Info } from "lucide-react";
import { ReactNode, useState } from "react";
import { clsx } from "../lib/format";

export function Tip({ content, children, side = "top" }: { content: ReactNode; children: ReactNode; side?: "top" | "bottom" | "left" | "right" }) {
  return (
    <RTooltip.Root delayDuration={250}>
      <RTooltip.Trigger asChild>{children}</RTooltip.Trigger>
      <RTooltip.Portal>
        <RTooltip.Content
          side={side}
          sideOffset={6}
          className="z-50 max-w-[260px] rounded-lg border border-line-strong bg-raised px-2.5 py-1.5 text-[12px] leading-snug text-ink shadow-pop"
        >
          {content}
        </RTooltip.Content>
      </RTooltip.Portal>
    </RTooltip.Root>
  );
}

export function Slider({
  label, value, min, max, step = 1, onChange, format, tip, disabled,
}: {
  label: string; value: number; min: number; max: number; step?: number;
  onChange: (v: number) => void; format?: (v: number) => string; tip?: string; disabled?: boolean;
}) {
  return (
    <div className={clsx("space-y-1.5", disabled && "opacity-40 pointer-events-none")}>
      <div className="flex items-center justify-between text-[12px]">
        <span className="flex items-center gap-1 text-muted">
          {label}
          {tip && (
            <Tip content={tip}>
              <Info size={12} className="text-dim hover:text-muted cursor-help" />
            </Tip>
          )}
        </span>
        <span className="num text-ink text-[11.5px]">{format ? format(value) : value}</span>
      </div>
      <RSlider.Root
        className="relative flex h-4 w-full touch-none select-none items-center"
        value={[value]} min={min} max={max} step={step}
        onValueChange={(v) => onChange(v[0])}
      >
        <RSlider.Track className="relative h-[3px] grow rounded-full bg-line-strong">
          <RSlider.Range className="absolute h-full rounded-full bg-accent" />
        </RSlider.Track>
        <RSlider.Thumb className="block h-3.5 w-3.5 rounded-full border-2 border-accent bg-bg shadow focus:outline-none focus:ring-4 focus:ring-accent/25" />
      </RSlider.Root>
    </div>
  );
}

export function Switch({ checked, onChange, label, tip }: { checked: boolean; onChange: (v: boolean) => void; label: string; tip?: string }) {
  return (
    <label className="flex cursor-pointer items-center justify-between gap-3 py-0.5 text-[13px]">
      <span className="flex items-center gap-1 text-ink">
        {label}
        {tip && (
          <Tip content={tip}>
            <Info size={12} className="text-dim hover:text-muted cursor-help" />
          </Tip>
        )}
      </span>
      <RSwitch.Root
        checked={checked}
        onCheckedChange={onChange}
        className="relative h-[18px] w-8 shrink-0 rounded-full border border-line-strong bg-raised transition-colors data-[state=checked]:border-accent data-[state=checked]:bg-accent/80"
      >
        <RSwitch.Thumb className="block h-3 w-3 translate-x-[2px] rounded-full bg-muted transition-transform data-[state=checked]:translate-x-[15px] data-[state=checked]:bg-white" />
      </RSwitch.Root>
    </label>
  );
}

export function Segmented<T extends string>({
  value, options, onChange, size = "md", full = false,
}: { value: T; options: { value: T; label: ReactNode; hint?: string }[]; onChange: (v: T) => void; size?: "sm" | "md"; full?: boolean }) {
  return (
    <div className={clsx("rounded-lg border border-line bg-bg p-0.5", full ? "flex w-full [&>*]:flex-1" : "inline-flex")}>
      {options.map((o) => {
        const btn = (
          <button
            key={o.value}
            onClick={() => onChange(o.value)}
            className={clsx(
              "rounded-md px-3 font-medium transition-colors",
              size === "sm" ? "h-6 text-[12px]" : "h-7 text-[13px]",
              value === o.value ? "bg-accent/15 text-accent ring-1 ring-inset ring-accent/40" : "text-muted hover:text-ink",
            )}
          >
            {o.label}
          </button>
        );
        return o.hint ? <Tip key={o.value} content={o.hint} side="bottom">{btn}</Tip> : btn;
      })}
    </div>
  );
}

export function Select<T extends string | number>({
  value, options, onChange, className,
}: { value: T; options: { value: T; label: string }[]; onChange: (v: T) => void; className?: string }) {
  return (
    <div className={clsx("relative", className)}>
      <select
        className="input w-full appearance-none pr-7"
        value={String(value)}
        onChange={(e) => {
          const o = options.find((x) => String(x.value) === e.target.value);
          if (o) onChange(o.value);
        }}
      >
        {options.map((o) => (
          <option key={String(o.value)} value={String(o.value)}>{o.label}</option>
        ))}
      </select>
      <ChevronDown size={14} className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 text-dim" />
    </div>
  );
}

export function Group({ title, children, defaultOpen = true, right }: { title: string; children: ReactNode; defaultOpen?: boolean; right?: ReactNode }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <section className="border-b border-line last:border-b-0">
      <button onClick={() => setOpen(!open)} className="flex w-full items-center justify-between px-4 py-3 text-left">
        <span className="panel-title">{title}</span>
        <span className="flex items-center gap-2">
          {right}
          <ChevronDown size={14} className={clsx("text-dim transition-transform", !open && "-rotate-90")} />
        </span>
      </button>
      {open && <div className="space-y-3.5 px-4 pb-4">{children}</div>}
    </section>
  );
}

export function Stat({ label, value, unit, tone }: { label: string; value: ReactNode; unit?: string; tone?: "good" | "warn" | "bad" }) {
  return (
    <div className="flex flex-col">
      <span className="text-[10.5px] uppercase tracking-[0.08em] text-dim">{label}</span>
      <span className={clsx("num text-[14px] leading-tight", tone === "good" && "text-good", tone === "warn" && "text-warn", tone === "bad" && "text-bad")}>
        {value}
        {unit && <span className="ml-0.5 text-[11px] text-muted">{unit}</span>}
      </span>
    </div>
  );
}

export function Kbd({ children }: { children: ReactNode }) {
  return <span className="kbd">{children}</span>;
}
