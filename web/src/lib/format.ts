export const ALGO_LABEL = { bm: "BM", sgbm: "SGBM" } as const;
export const ALGO_NAME = { bm: "Block Matching", sgbm: "Semi-Global Block Matching" } as const;

export function fmtM(v: number | null | undefined, digits = 2): string {
  if (v == null || !isFinite(v)) return "--";
  return `${v.toFixed(digits)} m`;
}

/** Uncertainty: cm below 1 m of error, otherwise m. */
export function fmtSigma(v: number | null | undefined): string {
  if (v == null || !isFinite(v)) return "";
  return v < 1 ? `± ${(v * 100).toFixed(v < 0.1 ? 1 : 0)} cm` : `± ${v.toFixed(2)} m`;
}

export function fmtPct(v: number | null | undefined, digits = 0): string {
  if (v == null || !isFinite(v)) return "--";
  return `${(v * 100).toFixed(digits)}%`;
}

export function fmtMs(v: number | null | undefined): string {
  if (v == null || !isFinite(v)) return "--";
  return v < 10 ? v.toFixed(1) : v.toFixed(0);
}

/** Position on the colour scale for depth z (1 = near, 0 = far), log-spaced like the engine. */
export function depthToT(z: number, zMin: number, zMax: number): number {
  return Math.log(z / zMax) / Math.log(zMin / zMax);
}

export function niceTicks(zMin: number, zMax: number): number[] {
  const cands = [0.1, 0.2, 0.3, 0.5, 0.75, 1, 1.5, 2, 3, 4, 5, 7, 10, 15, 20, 30, 50];
  return cands.filter((v) => v >= zMin - 1e-6 && v <= zMax + 1e-6);
}

export function dist3(a: { x: number | null; y: number | null; z: number | null }, b: typeof a): number | null {
  if (a.x == null || a.y == null || a.z == null || b.x == null || b.y == null || b.z == null) return null;
  return Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z);
}

export function clsx(...xs: (string | false | null | undefined)[]): string {
  return xs.filter(Boolean).join(" ");
}
