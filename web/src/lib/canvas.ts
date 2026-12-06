import { useEffect, useRef, useState } from "react";

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** Largest rect with the image's aspect ratio that fits the box, centred. */
export function fitRect(boxW: number, boxH: number, imgW: number, imgH: number): Rect {
  if (!imgW || !imgH || !boxW || !boxH) return { x: 0, y: 0, w: boxW, h: boxH };
  const s = Math.min(boxW / imgW, boxH / imgH);
  const w = imgW * s;
  const h = imgH * s;
  return { x: (boxW - w) / 2, y: (boxH - h) / 2, w, h };
}

/** Tracks an element's CSS size and keeps a canvas at device-pixel resolution. */
export function useCanvasSize<T extends HTMLElement>() {
  const ref = useRef<T | null>(null);
  const [size, setSize] = useState({ w: 0, h: 0, dpr: 1 });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(() => {
      const r = el.getBoundingClientRect();
      setSize({ w: Math.round(r.width), h: Math.round(r.height), dpr: window.devicePixelRatio || 1 });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return { ref, size };
}

export function prepCanvas(c: HTMLCanvasElement, w: number, h: number, dpr: number): CanvasRenderingContext2D | null {
  const W = Math.max(1, Math.round(w * dpr));
  const H = Math.max(1, Math.round(h * dpr));
  if (c.width !== W || c.height !== H) {
    c.width = W;
    c.height = H;
  }
  const ctx = c.getContext("2d");
  if (!ctx) return null;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.setLineDash([]);
  ctx.globalAlpha = 1;
  ctx.clearRect(0, 0, w, h);
  ctx.imageSmoothingQuality = "high";
  return ctx;
}

/** drawImage that skips a bitmap that has already been freed instead of throwing. */
export function safeDraw(ctx: CanvasRenderingContext2D, img: CanvasImageSource, ...args: number[]): boolean {
  try {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    (ctx.drawImage as any)(img, ...args);
    return true;
  } catch {
    return false;
  }
}
