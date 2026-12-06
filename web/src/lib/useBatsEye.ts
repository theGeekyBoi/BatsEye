import { useCallback, useEffect, useRef, useState } from "react";
import type { AppState, Config, DeepPartial, FrameHeader, ProbedCamera, Readings, Toast } from "./types";

export interface Frames {
  header: FrameHeader | null;
  bitmaps: Record<string, ImageBitmap>;
}

const HISTORY = 120;

/** WebSocket connection to the engine: state, frames, and a send function. */
export function useBatsEye() {
  const [connected, setConnected] = useState(false);
  const [state, setState] = useState<AppState | null>(null);
  const [frame, setFrame] = useState<Frames>({ header: null, bitmaps: {} });
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [hoverNow, setHoverNow] = useState<Readings | null>(null);
  const [probed, setProbed] = useState<ProbedCamera[] | null>(null);
  const fpsHistory = useRef<number[]>([]);
  const wsRef = useRef<WebSocket | null>(null);
  const bitmapsRef = useRef<Record<string, ImageBitmap>>({});
  // Replaced bitmaps are freed one frame later: a redraw triggered in between
  // (e.g. by the mouse moving over the depth map) may still use them.
  const retired = useRef<ImageBitmap[]>([]);
  const toastId = useRef(1);
  const decoding = useRef(false);

  const pushToast = useCallback((level: Toast["level"], message: string) => {
    const id = toastId.current++;
    setToasts((t) => [...t.slice(-3), { id, level, message }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), level === "error" ? 8000 : 4200);
  }, []);

  useEffect(() => {
    let closed = false;
    let retry = 500;
    let timer: number | undefined;

    const connect = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      const ws = new WebSocket(`${proto}://${location.host}/ws`);
      ws.binaryType = "arraybuffer";
      wsRef.current = ws;
      ws.onopen = () => {
        setConnected(true);
        retry = 500;
      };
      ws.onclose = () => {
        setConnected(false);
        if (!closed) timer = window.setTimeout(connect, (retry = Math.min(retry * 1.6, 5000)));
      };
      ws.onmessage = async (ev) => {
        if (typeof ev.data === "string") {
          const msg = JSON.parse(ev.data);
          if (msg.type === "state") setState(msg as AppState);
          else if (msg.type === "toast") pushToast(msg.level, msg.message);
          else if (msg.type === "hover") setHoverNow(msg as Readings);
          else if (msg.type === "cameras") setProbed(msg.cameras as ProbedCamera[]);
          else if (msg.type === "eval_done") pushToast("success", "Evaluation capture finished");
          return;
        }
        // Binary frame. Skip it if the previous one is still decoding: newest wins.
        if (decoding.current) return;
        decoding.current = true;
        try {
          const buf = ev.data as ArrayBuffer;
          const dv = new DataView(buf);
          const hl = dv.getUint32(0, true);
          const header = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, hl))) as FrameHeader;
          const base = 4 + hl;
          const decoded = await Promise.all(
            header.images.map((im) =>
              createImageBitmap(new Blob([new Uint8Array(buf, base + im.offset, im.length)], { type: "image/jpeg" })),
            ),
          );
          const next = { ...bitmapsRef.current };
          retired.current.forEach((b) => b.close?.());
          retired.current = [];
          header.images.forEach((im, i) => {
            if (next[im.name]) retired.current.push(next[im.name]);
            next[im.name] = decoded[i];
          });
          bitmapsRef.current = next;
          const h = fpsHistory.current;
          h.push(header.fps);
          if (h.length > HISTORY) h.shift();
          setFrame({ header, bitmaps: next });
          if (header.hover) setHoverNow(header.hover);
        } catch (e) {
          console.error(e);
        } finally {
          decoding.current = false;
        }
      };
    };
    connect();
    return () => {
      closed = true;
      if (timer) clearTimeout(timer);
      wsRef.current?.close();
    };
  }, [pushToast]);

  const send = useCallback((msg: Record<string, unknown>) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg));
  }, []);

  // Settings patches are merged locally right away (sliders feel instant) and
  // sent debounced, so dragging a slider doesn't rebuild the matcher 60x/s.
  const pending = useRef<Record<string, unknown>>({});
  const debounce = useRef<number | undefined>();
  const patchSettings = useCallback(
    (patch: DeepPartial<Config>) => {
      pending.current = merge(pending.current, patch as Record<string, unknown>);
      setState((s) => (s ? { ...s, config: merge(s.config as never, patch as never) as unknown as Config } : s));
      clearTimeout(debounce.current);
      debounce.current = window.setTimeout(() => {
        send({ type: "settings", patch: pending.current });
        pending.current = {};
      }, 140);
    },
    [send],
  );

  return { connected, state, frame, toasts, hoverNow, setHoverNow, send, patchSettings, pushToast, fpsHistory, probed, setProbed };
}

function merge(a: Record<string, unknown>, b: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = { ...a };
  for (const [k, v] of Object.entries(b)) {
    if (v && typeof v === "object" && !Array.isArray(v) && typeof out[k] === "object" && out[k] !== null) {
      out[k] = merge(out[k] as Record<string, unknown>, v as Record<string, unknown>);
    } else out[k] = v;
  }
  return out;
}
