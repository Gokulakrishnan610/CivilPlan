// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import type { Building, Opening, Point, Stair, Wall } from "./types";

export const sub = (a: Point, b: Point): Point => [a[0] - b[0], a[1] - b[1]];
export const add = (a: Point, b: Point): Point => [a[0] + b[0], a[1] + b[1]];
export const mul = (a: Point, k: number): Point => [a[0] * k, a[1] * k];
export const dot = (a: Point, b: Point) => a[0] * b[0] + a[1] * b[1];
export const len = (a: Point) => Math.hypot(a[0], a[1]);
export const dist = (a: Point, b: Point) => Math.hypot(a[0] - b[0], a[1] - b[1]);
export const unit = (a: Point): Point => {
  const n = len(a);
  return n > 1e-9 ? [a[0] / n, a[1] / n] : [1, 0];
};
export const perp = (a: Point): Point => [-a[1], a[0]];

export function wallFrame(w: Wall) {
  const d = unit(sub(w.end, w.start));
  return { d, n: perp(d), L: dist(w.start, w.end) };
}

/** Closest point on segment and its distance-along parameter. */
export function projectOnWall(p: Point, w: Wall) {
  const { d, L } = wallFrame(w);
  const s = Math.max(0, Math.min(L, dot(sub(p, w.start), d)));
  const q = add(w.start, mul(d, s));
  return { s, q, dist: dist(p, q) };
}

/** Rectangle (4 corners) of the wall between s0 and s1 along it. */
export function wallRect(w: Wall, s0: number, s1: number): Point[] {
  const { d, n } = wallFrame(w);
  const h = w.thickness / 2;
  const a = add(w.start, mul(d, s0));
  const b = add(w.start, mul(d, s1));
  return [add(a, mul(n, h)), add(b, mul(n, h)), add(b, mul(n, -h)), add(a, mul(n, -h))];
}

/** Solid parts of a wall in plan (gaps where openings are). */
export function wallSolidRanges(w: Wall, openings: Opening[]): [number, number][] {
  const { L } = wallFrame(w);
  const ops = openings.filter((o) => o.wall_id === w.id).sort((a, b) => a.offset - b.offset);
  const out: [number, number][] = [];
  let cur = 0;
  for (const o of ops) {
    const o0 = Math.max(0, o.offset - o.width / 2);
    const o1 = Math.min(L, o.offset + o.width / 2);
    if (o0 > cur + 0.5) out.push([cur, o0]);
    cur = Math.max(cur, o1);
  }
  if (L > cur + 0.5) out.push([cur, L]);
  return out;
}

export function polygonCentroid(poly: Point[]): Point {
  let a = 0,
    cx = 0,
    cy = 0;
  for (let i = 0; i < poly.length; i++) {
    const [x0, y0] = poly[i];
    const [x1, y1] = poly[(i + 1) % poly.length];
    const f = x0 * y1 - x1 * y0;
    a += f;
    cx += (x0 + x1) * f;
    cy += (y0 + y1) * f;
  }
  if (Math.abs(a) < 1e-9) return poly[0] ?? [0, 0];
  return [cx / (3 * a), cy / (3 * a)];
}

export function bounds(b: Building): { min: Point; max: Point } | null {
  const pts: Point[] = b.walls.flatMap((w) => [w.start, w.end]);
  if (!pts.length) return null;
  const xs = pts.map((p) => p[0]);
  const ys = pts.map((p) => p[1]);
  return { min: [Math.min(...xs), Math.min(...ys)], max: [Math.max(...xs), Math.max(...ys)] };
}

export function allEndpoints(b: Building): Point[] {
  return b.walls.flatMap((w) => [w.start, w.end]);
}

export const fmtMm = (mm: number) => (Math.abs(mm) >= 1000 ? `${(mm / 1000).toFixed(2)} m` : `${Math.round(mm)} mm`);

export function confidenceLevel(c: number): "high" | "medium" | "low" {
  return c >= 0.9 ? "high" : c >= 0.7 ? "medium" : "low";
}

/** Footprint corners of a furniture item (rotation in degrees, CCW). */
export function furnitureRect(pos: Point, size: [number, number, number], rotation: number): Point[] {
  const r = (rotation * Math.PI) / 180;
  const c = Math.cos(r);
  const s = Math.sin(r);
  const w = size[0] / 2;
  const d = size[1] / 2;
  return ([[-w, -d], [w, -d], [w, d], [-w, d]] as Point[]).map(([x, y]) => [pos[0] + x * c - y * s, pos[1] + x * s + y * c]);
}

/** Local (x, y) of an item → world plan point. */
export function furnitureLocal(pos: Point, rotation: number, p: Point): Point {
  const r = (rotation * Math.PI) / 180;
  return [pos[0] + p[0] * Math.cos(r) - p[1] * Math.sin(r), pos[1] + p[0] * Math.sin(r) + p[1] * Math.cos(r)];
}

/** Floors from bottom to top. */
export function sortedLevels(b: Building) {
  return [...(b.levels?.length ? b.levels : [{ id: "L0", name: "Ground floor", elevation: 0 }])].sort((x, y) => x.elevation - y.elevation);
}

/** Only one floor's elements (the plan view and walk mode work on one floor). */
export function levelView(b: Building, lid: string): Building {
  const walls = b.walls.filter((w) => w.level === lid);
  const ids = new Set(walls.map((w) => w.id));
  return {
    ...b,
    walls,
    openings: b.openings.filter((o) => ids.has(o.wall_id)),
    rooms: b.rooms.filter((r) => r.level === lid),
    furniture: b.furniture.filter((f) => (f.level ?? "L0") === lid),
    stairs: b.stairs.filter((s) => (s.level ?? "L0") === lid),
  };
}

/** element id → floor id, for every part of the model (slab/roof nodes are named by floor id). */
export function levelIndex(b: Building): Map<string, string> {
  const m = new Map<string, string>();
  const wl = new Map(b.walls.map((w) => [w.id, w.level]));
  for (const w of b.walls) m.set(w.id, w.level);
  for (const o of b.openings) m.set(o.id, wl.get(o.wall_id) ?? "L0");
  for (const r of b.rooms) m.set(r.id, r.level);
  for (const f of b.furniture) m.set(f.id, f.level ?? "L0");
  for (const s of b.stairs) m.set(s.id, s.level ?? "L0");
  for (const lv of b.levels ?? []) m.set(lv.id, lv.id);
  return m;
}

// ---- stairs (same geometry as engine/cbr/stairs.py)

const STAIR_GAP = 100;

export function stairFlightWidth(st: Stair): number {
  return st.kind === "dogleg" ? (st.width - STAIR_GAP) / 2 : st.width;
}

function stairSplit(treads: number): [number, number] {
  const rest = Math.max(treads - 1, 2);
  const n1 = Math.ceil(rest / 2);
  return [n1, rest - n1];
}

export function stairGoing(st: Stair): number {
  if (st.kind === "dogleg") return (st.length - stairFlightWidth(st)) / Math.max(stairSplit(st.treads)[0], 1);
  return st.length / Math.max(st.treads, 1);
}

/** Tread and landing rectangles in the stair's local mm: [x0, y0, x1, y1]. */
export function stairSteps(st: Stair): [number, number, number, number][] {
  const W = st.width, L = st.length, g = stairGoing(st);
  if (st.kind !== "dogleg") return Array.from({ length: st.treads }, (_, i) => [-W / 2, -L / 2 + i * g, W / 2, -L / 2 + (i + 1) * g]);
  const fw = stairFlightWidth(st);
  const [n1, n2] = stairSplit(st.treads);
  const out: [number, number, number, number][] = [];
  for (let i = 0; i < n1; i++) out.push([-W / 2, -L / 2 + i * g, -W / 2 + fw, -L / 2 + (i + 1) * g]);
  out.push([-W / 2, L / 2 - fw, W / 2, L / 2]);
  for (let j = 0; j < n2; j++) out.push([W / 2 - fw, L / 2 - fw - (j + 1) * g, W / 2, L / 2 - fw - j * g]);
  return out;
}

/** The walking line up the stair (local mm), for the UP arrow. */
export function stairWalk(st: Stair): [number, number][] {
  const W = st.width, L = st.length, g = stairGoing(st);
  if (st.kind !== "dogleg") return [[0, -L / 2 + g * 0.5], [0, L / 2 - g * 0.4]];
  const fw = stairFlightWidth(st);
  const n2 = stairSplit(st.treads)[1];
  const xa = -W / 2 + fw / 2, xb = W / 2 - fw / 2, yl = L / 2 - fw / 2;
  return [[xa, -L / 2 + g * 0.5], [xa, yl], [xb, yl], [xb, L / 2 - fw - n2 * g + g * 0.4]];
}
