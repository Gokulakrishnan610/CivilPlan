// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  add,
  allEndpoints,
  bounds,
  confidenceLevel,
  dist,
  fmtMm,
  furnitureLocal,
  furnitureRect,
  levelView,
  mul,
  perp,
  polygonCentroid,
  projectOnWall,
  sortedLevels,
  sub,
  unit,
  wallFrame,
  wallRect,
  wallSolidRanges,
  stairSteps,
  stairWalk,
} from "../lib/geom";
import { api } from "../lib/api";
import { useStore } from "../lib/store";
import type { Building, Furniture, Opening, Point, Room, Stair, Wall } from "../lib/types";

type VB = { x: number; y: number; w: number; h: number };

// world (mm, y up) <-> svg (y down)
const S = (p: Point): string => `${p[0]},${-p[1]}`;
const poly = (pts: Point[]) => pts.map(S).join(" ");

const ROOM_FILL: [RegExp, string][] = [
  [/bed|master|guest|study|dress/i, "#efe1cd"],
  [/bath|toilet|wc|wash|utility|laundry/i, "#dfeaf0"],
  [/kitchen|dining|store|pooja|puja/i, "#f3eadb"],
];
const roomFill = (r: Room) => ROOM_FILL.find(([rx]) => rx.test(r.name))?.[1] ?? "#ece8e0";
const HEAT = { high: "#2f8f5b", medium: "#d9970f", low: "#c8402f" };

type Drag =
  | { kind: "pan"; startPx: Point; vb: VB; moved: boolean }
  | { kind: "wall"; wall: Wall; start: Point; cur: Point; px: Point; active: boolean }
  | { kind: "end"; wall: Wall; end: "start" | "end"; cur: Point; px: Point; active: boolean }
  | { kind: "opening"; op: Opening; wall: Wall; cur: number; px: Point; active: boolean }
  | { kind: "furniture"; f: Furniture; start: Point; cur: Point; px: Point; active: boolean };

/** A press only becomes a drag after the pointer travels this far (screen px), so clicks never nudge things. */
const DRAG_PX = 5;

/** Does [c-w/2, c+w/2] overlap another opening on the same wall? */
function overlapping(b: Building, wallId: string, c: number, width: number, self?: string): Opening | undefined {
  return b.openings.find(
    (o) => o.wall_id === wallId && o.id !== self && c - width / 2 < o.offset + o.width / 2 - 1 && c + width / 2 > o.offset - o.width / 2 + 1,
  );
}

export function PlanView() {
  const { building, selection, tool, heatmap, select, run, setTool, notify, catalogue, underlay, level, compare, setCompare } = useStore();
  const catOf = (asset: string) => catalogue?.assets.find((a) => a.id === asset)?.category ?? "other";
  const svgRef = useRef<SVGSVGElement>(null);
  const [vb, setVb] = useState<VB>({ x: -1000, y: -9000, w: 12000, h: 10000 });
  const [hover, setHover] = useState<Point | null>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [chain, setChain] = useState<Point | null>(null); // wall tool: start of next wall
  const [cal, setCal] = useState<Point[]>([]);
  const [calOpen, setCalOpen] = useState(false);
  const fitted = useRef<string | null>(null);

  const full = building!;
  const b = useMemo(() => levelView(full, level), [full, level]);
  const levels = sortedLevels(full);
  const li = levels.findIndex((l) => l.id === level);
  const below = useMemo(() => (li > 0 ? levelView(full, levels[li - 1].id) : null), [full, li]); // eslint-disable-line react-hooks/exhaustive-deps
  const pxToMm = useCallback(() => {
    const el = svgRef.current;
    if (!el) return 10;
    const r = el.getBoundingClientRect();
    return Math.max(vb.w / r.width, vb.h / r.height);
  }, [vb]);

  // Fit the drawing when a project opens.
  useEffect(() => {
    if (fitted.current === b.id) return;
    const el = svgRef.current;
    if (!el) return;
    fitted.current = b.id;
    const bb = bounds(full) ?? { min: [0, 0] as Point, max: [10000, 8000] as Point };
    const r = el.getBoundingClientRect();
    const pad = 2500;
    const w = bb.max[0] - bb.min[0] + pad * 2;
    const h = bb.max[1] - bb.min[1] + pad * 2;
    const k = Math.max(w / r.width, h / r.height);
    const W = r.width * k;
    const H = r.height * k;
    const cx = (bb.min[0] + bb.max[0]) / 2;
    const cy = -(bb.min[1] + bb.max[1]) / 2;
    setVb({ x: cx - W / 2, y: cy - H / 2, w: W, h: H });
  }, [b]);

  useEffect(() => {
    setChain(null);
    setCal([]);
  }, [tool]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setDrag(null);
      const t = e.target as HTMLElement;
      if (e.key.toLowerCase() === "r" && !e.metaKey && !e.ctrlKey && t.tagName !== "INPUT" && t.tagName !== "SELECT") {
        const st = useStore.getState();
        const f = st.building?.furniture.find((x) => x.id === st.selection);
        if (f && st.view === "plan") void st.run("update_furniture", { id: f.id, rotation: (f.rotation + (e.shiftKey ? -90 : 90) + 360) % 360 });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const toWorld = (e: { clientX: number; clientY: number }): Point => {
    const el = svgRef.current!;
    const pt = el.createSVGPoint();
    pt.x = e.clientX;
    pt.y = e.clientY;
    const m = el.getScreenCTM()!.inverse();
    const q = pt.matrixTransform(m);
    return [q.x, -q.y];
  };

  /** Snap to wall ends, then to 90° from an anchor, then to a 10 mm grid. */
  const snap = (p: Point, anchor?: Point | null, exclude?: Point): { p: Point; kind: string } => {
    const tol = 14 * pxToMm();
    let best: Point | null = null;
    let bd = tol;
    for (const q of allEndpoints(b)) {
      if (exclude && dist(q, exclude) < 1) continue;
      const d = dist(p, q);
      if (d < bd) {
        bd = d;
        best = q;
      }
    }
    if (best) return { p: [...best] as Point, kind: "end" };
    let out: Point = p;
    if (anchor) {
      const v = sub(p, anchor);
      const ang = (Math.atan2(v[1], v[0]) * 180) / Math.PI;
      const a = ((ang % 90) + 90) % 90;
      if (a < 6 || a > 84) {
        out = Math.abs(v[0]) > Math.abs(v[1]) ? [p[0], anchor[1]] : [anchor[0], p[1]];
      }
    }
    return { p: [Math.round(out[0] / 10) * 10, Math.round(out[1] / 10) * 10], kind: "grid" };
  };

  const nearestWall = (p: Point): { wall: Wall; s: number } | null => {
    let best: { wall: Wall; s: number; d: number } | null = null;
    for (const w of b.walls) {
      const pr = projectOnWall(p, w);
      const lim = w.thickness / 2 + 12 * pxToMm();
      if (pr.dist <= lim && (!best || pr.dist < best.d)) best = { wall: w, s: pr.s, d: pr.dist };
    }
    return best;
  };

  // ---------------- pointer handling ----------------
  const onWheel = (e: React.WheelEvent) => {
    const p = toWorld(e);
    const k = Math.exp(e.deltaY * 0.0015);
    const sy = -p[1];
    setVb((v) => {
      const w = Math.min(400000, Math.max(800, v.w * k));
      const f = w / v.w;
      return { x: p[0] - (p[0] - v.x) * f, y: sy - (sy - v.y) * f, w, h: v.h * f };
    });
  };

  const onDown = (e: React.PointerEvent) => {
    if (e.button === 2) return;
    (e.target as Element).setPointerCapture?.(e.pointerId);
    const p = toWorld(e);
    const target = (e.target as Element).closest("[data-id]") as HTMLElement | null;
    const id = target?.dataset.id ?? null;
    const role = target?.dataset.role;

    if (e.button === 1 || e.altKey) {
      setDrag({ kind: "pan", startPx: [e.clientX, e.clientY], vb, moved: false });
      return;
    }
    if (tool === "wall") {
      const s = snap(p, chain).p;
      if (!chain) setChain(s);
      else {
        if (dist(s, chain) >= 100) {
          void run("add_wall", { start: chain, end: s, level }).then((ok) => ok && setChain(s));
        }
      }
      return;
    }
    if (tool === "door" || tool === "window") {
      const hit = nearestWall(p);
      if (!hit) return;
      const clash = overlapping(b, hit.wall.id, hit.s, tool === "door" ? 900 : 1200);
      if (clash) {
        // Clicking an existing opening with the tool selects it instead of stacking a second one.
        setTool("select");
        select(clash.id);
        notify(`There's already a ${clash.kind === "void" ? "doorway" : clash.kind} here. Change its type in Inspect.`);
        return;
      }
      void run("add_opening", { wall_id: hit.wall.id, kind: tool, offset: Math.round(hit.s) });
      return;
    }
    if (tool === "stair") {
      // a straight flight, 1 m wide, way up = +y; flip or turn it in Inspect
      void run("add_stair", { position: snap(p).p, level, treads: 12, width: 1000 }).then((ok) => {
        if (ok) {
          setTool("select");
          const st = useStore.getState().building?.stairs.at(-1);
          if (st) select(st.id);
        }
      });
      return;
    }
    if (tool === "trace") {
      void api.trace(b.id, p).then(
        (w) => run("add_wall", { start: w.start, end: w.end, thickness: w.thickness }),
        (err) => notify(err instanceof Error ? err.message : String(err), "error"),
      );
      return;
    }
    if (tool === "calibrate") {
      const s = snap(p).p;
      const next = [...cal, s].slice(-2);
      setCal(next);
      if (next.length === 2) setCalOpen(true);
      return;
    }
    // select tool
    const px: Point = [e.clientX, e.clientY];
    if (id && role === "end") {
      const w = b.walls.find((x) => x.id === id);
      if (w) setDrag({ kind: "end", wall: w, end: target!.dataset.end as "start" | "end", cur: w[target!.dataset.end as "start" | "end"], px, active: false });
      return;
    }
    if (id?.startsWith("w")) {
      const w = b.walls.find((x) => x.id === id);
      select(id);
      if (w) setDrag({ kind: "wall", wall: w, start: p, cur: p, px, active: false });
      return;
    }
    if (id?.startsWith("o")) {
      const o = b.openings.find((x) => x.id === id);
      const w = o && b.walls.find((x) => x.id === o.wall_id);
      select(id);
      if (o && w) setDrag({ kind: "opening", op: o, wall: w, cur: o.offset, px, active: false });
      return;
    }
    if (id?.startsWith("f")) {
      const f = b.furniture.find((x) => x.id === id);
      select(id);
      if (f) setDrag({ kind: "furniture", f, start: p, cur: f.position, px, active: false });
      return;
    }
    if (id?.startsWith("r") || id?.startsWith("s")) {
      select(id);
      return;
    }
    setDrag({ kind: "pan", startPx: [e.clientX, e.clientY], vb, moved: false });
  };

  const onMove = (e: React.PointerEvent) => {
    const p = toWorld(e);
    setHover(p);
    if (!drag) return;
    if (drag.kind === "pan") {
      const k = pxToMm();
      const dx = (e.clientX - drag.startPx[0]) * k;
      const dy = (e.clientY - drag.startPx[1]) * k;
      if (Math.abs(e.clientX - drag.startPx[0]) + Math.abs(e.clientY - drag.startPx[1]) > 3) drag.moved = true;
      setVb({ ...drag.vb, x: drag.vb.x - dx, y: drag.vb.y - dy });
      return;
    }
    const active = drag.active || Math.hypot(e.clientX - drag.px[0], e.clientY - drag.px[1]) > DRAG_PX;
    if (!active) return;
    if (drag.kind === "furniture") {
      const np: Point = [drag.f.position[0] + p[0] - drag.start[0], drag.f.position[1] + p[1] - drag.start[1]];
      setDrag({ ...drag, cur: [Math.round(np[0] / 10) * 10, Math.round(np[1] / 10) * 10], active });
    } else if (drag.kind === "wall") setDrag({ ...drag, cur: p, active });
    else if (drag.kind === "end") {
      const other = drag.end === "start" ? drag.wall.end : drag.wall.start;
      setDrag({ ...drag, cur: snap(p, other, drag.wall[drag.end]).p, active });
    } else if (drag.kind === "opening") {
      const L = dist(drag.wall.start, drag.wall.end);
      const s = Math.round(projectOnWall(p, drag.wall).s / 10) * 10;
      setDrag({ ...drag, cur: Math.max(drag.op.width / 2, Math.min(L - drag.op.width / 2, s)), active });
    }
  };

  const onUp = () => {
    const d = drag;
    setDrag(null);
    if (!d) return;
    if (d.kind === "pan") {
      if (!d.moved && tool === "select") select(null);
      return;
    }
    if (!d.active) return; // it was a click: selection already happened on press
    if (d.kind === "furniture") {
      if (dist(d.cur, d.f.position) > 1) void run("update_furniture", { id: d.f.id, position: d.cur });
      return;
    }
    if (d.kind === "wall") {
      const { n } = wallFrame(d.wall);
      const off = Math.round((sub(d.cur, d.start)[0] * n[0] + sub(d.cur, d.start)[1] * n[1]) / 10) * 10;
      if (off !== 0) void run("move_wall", { id: d.wall.id, distance: off });
    } else if (d.kind === "end") {
      if (dist(d.cur, d.wall[d.end]) > 1) void run("move_wall_endpoint", { id: d.wall.id, end: d.end, to: d.cur });
    } else if (d.kind === "opening") {
      if (Math.abs(d.cur - d.op.offset) > 1) {
        const clash = overlapping(b, d.wall.id, d.cur, d.op.width, d.op.id);
        if (clash) notify(`That would overlap ${clash.kind === "void" ? "a doorway" : `a ${clash.kind}`}. Move it somewhere free on the wall.`, "error");
        else void run("update_opening", { id: d.op.id, offset: d.cur });
      }
    }
  };

  const onDouble = () => {
    if (tool === "wall") setChain(null);
  };

  // ---------------- derived preview geometry ----------------
  const previewWalls = useMemo(() => {
    if (!drag || drag.kind === "pan" || !drag.active) return null;
    if (drag.kind === "wall") {
      const { n } = wallFrame(drag.wall);
      const off = sub(drag.cur, drag.start);
      const k = off[0] * n[0] + off[1] * n[1];
      return { wall: drag.wall, a: add(drag.wall.start, mul(n, k)), b: add(drag.wall.end, mul(n, k)), label: fmtMm(Math.abs(k)) };
    }
    if (drag.kind === "end") {
      const other = drag.end === "start" ? drag.wall.end : drag.wall.start;
      return { wall: drag.wall, a: other, b: drag.cur, label: fmtMm(dist(other, drag.cur)) };
    }
    return null;
  }, [drag]);

  const k = pxToMm();
  const selWall = b.walls.find((w) => w.id === selection);
  const wallPreview = tool === "wall" && chain && hover ? snap(hover, chain).p : null;
  const openingHover = (tool === "door" || tool === "window") && hover ? nearestWall(hover) : null;

  const hint =
    tool === "wall"
      ? chain
        ? "Click to finish this wall · double-click or Esc to stop"
        : "Click to start a wall (snaps to wall ends and 90°)"
      : tool === "door" || tool === "window"
        ? `Click on a wall to add a ${tool}`
        : tool === "stair"
          ? "Click where the stair should be (1 m wide, 12 treads; turn or flip it in Inspect)"
          : tool === "trace"
          ? "Click a wall in the scan (on it, or between its two lines) to trace it"
          : tool === "calibrate"
          ? cal.length === 0
            ? "Click the first end of a dimension you know"
            : "Click the other end"
          : null;

  return (
    <>
      <svg
        ref={svgRef}
        viewBox={`${vb.x} ${vb.y} ${vb.w} ${vb.h}`}
        onWheel={onWheel}
        onPointerDown={onDown}
        onPointerMove={onMove}
        onPointerUp={onUp}
        onPointerLeave={() => setHover(null)}
        onDoubleClick={onDouble}
        onContextMenu={(e) => {
          e.preventDefault();
          setChain(null);
        }}
        className={`plan tool-${tool}`}
        style={{ cursor: drag?.kind === "pan" ? "grabbing" : tool === "select" ? "default" : "crosshair" }}
        role="img"
        aria-label={`Floor plan of ${b.name}`}
      >
        <Grid vb={vb} />
        {full.site && <SiteShape site={full.site} k={k} />}
        {below && (
          <g pointerEvents="none" opacity={0.28}>
            {below.walls.map((w) => (
              <polygon key={w.id} points={poly(wallRect(w, 0, dist(w.start, w.end)))} fill="none" stroke="#7a7266"
                strokeWidth={1 * k} strokeDasharray={`${5 * k} ${3 * k}`} />
            ))}
          </g>
        )}
        {b.rooms.map((r) => (
          <RoomShape key={r.id} r={r} selected={selection === r.id} k={k} />
        ))}
        {/* the stair coming up from the floor below, drawn the way plans show it: treads and "DN" */}
        {below?.stairs.map((st) => {
          const L = (x: number, y: number): Point => furnitureLocal(st.position, st.rotation, [x, y]);
          const walk = stairWalk(st).map(([x, y]) => L(x, y));
          const mid = walk[Math.floor(walk.length / 2)];
          return (
            <g key={`dn-${st.id}`} pointerEvents="none" opacity={0.75}>
              {stairSteps(st).map(([x0, y0, x1, y1], i) => (
                <polygon key={i} points={poly([L(x0, y0), L(x1, y0), L(x1, y1), L(x0, y1)])} fill="#f3efe7"
                  stroke="#8a8174" strokeWidth={0.8 * k} strokeDasharray={`${4 * k} ${3 * k}`} />
              ))}
              <polyline points={poly([...walk].reverse())} fill="none" stroke="#8a8174" strokeWidth={1.2 * k} />
              <text x={mid[0]} y={-mid[1]} fontSize={12 * k} textAnchor="middle" fill="#6f685c" fontWeight={600}>DN</text>
            </g>
          );
        })}
        {/* the scanned drawing sits over the room colours (multiply), under walls and furniture */}
        {b.source.underlay && underlay > 0 && (() => {
          const u = b.source.underlay;
          const s = u.mm_per_px;
          return (
            <image href={api.underlayUrl(b.id)} x={-u.ox} y={-(u.h * s - u.oy)} width={u.w * s} height={u.h * s}
              opacity={underlay} preserveAspectRatio="none" pointerEvents="none" style={{ mixBlendMode: "multiply" }} />
          );
        })()}
        {b.furniture.map((f) => (
          <FurnitureShape key={f.id} f={drag?.kind === "furniture" && drag.active && drag.f.id === f.id ? { ...f, position: drag.cur } : f}
            k={k} selected={selection === f.id} cat={catOf(f.asset)} />
        ))}
        {b.stairs.map((st) => (
          <StairShape key={st.id} st={st} k={k} selected={selection === st.id} />
        ))}
        {b.walls.map((w) => (
          <WallShape key={w.id} w={w} b={b} k={k} selected={selection === w.id} heat={heatmap} hidden={drag?.kind === "wall" && drag.active && drag.wall.id === w.id} />
        ))}
        {b.openings.map((o) => (
          <OpeningShape key={o.id} o={o} b={b} k={k} heat={heatmap} selected={selection === o.id}
            offset={drag?.kind === "opening" && drag.active && drag.op.id === o.id ? drag.cur : undefined} />
        ))}

        {compare && (
          <g pointerEvents="none">
            {compare.diff.overlay.filter((o) => o.level === level).map((o) => (
              <line key={o.id} x1={o.start[0]} y1={-o.start[1]} x2={o.end[0]} y2={-o.end[1]}
                stroke={o.kind === "removed" ? "var(--err)" : "#d9970f"} strokeOpacity={0.55} strokeWidth={o.thickness}
                strokeDasharray={`${o.thickness * 0.8} ${o.thickness * 0.5}`} />
            ))}
            {b.walls.filter((w) => compare.diff.walls.added.includes(w.id) || compare.diff.walls.changed.includes(w.id)).map((w) => (
              <polygon key={w.id} points={poly(wallRect(w, 0, dist(w.start, w.end)))} fill="#2f8f5b" opacity={0.55} />
            ))}
          </g>
        )}

        {selWall && tool === "select" && (
          <>
            <Dimension a={selWall.start} b={selWall.end} off={selWall.thickness / 2 + 22 * k} k={k} />
            {(["start", "end"] as const).map((end) => (
              <circle key={end} data-id={selWall.id} data-role="end" data-end={end} cx={selWall[end][0]} cy={-selWall[end][1]}
                r={6 * k} fill="#fff" stroke="var(--accent)" strokeWidth={2 * k} style={{ cursor: "move" }} />
            ))}
          </>
        )}

        {previewWalls && (
          <>
            <polygon points={poly(wallRect({ ...previewWalls.wall, start: previewWalls.a, end: previewWalls.b }, 0, dist(previewWalls.a, previewWalls.b)))}
              fill="var(--accent)" opacity={0.35} />
            <Label at={previewWalls.b} text={previewWalls.label} k={k} />
          </>
        )}

        {wallPreview && chain && (
          <>
            <line x1={chain[0]} y1={-chain[1]} x2={wallPreview[0]} y2={-wallPreview[1]} stroke="var(--accent)"
              strokeWidth={b.settings.default_wall_thickness} opacity={0.4} />
            <Label at={wallPreview} text={fmtMm(dist(chain, wallPreview))} k={k} />
          </>
        )}
        {tool === "wall" && hover && !chain && <Cross at={snap(hover).p} k={k} />}

        {openingHover && (() => {
          const half = tool === "door" ? 450 : 600;
          const clash = overlapping(b, openingHover.wall.id, openingHover.s, half * 2);
          return (
            <polygon points={poly(wallRect(openingHover.wall, openingHover.s - half, openingHover.s + half))}
              fill={clash ? "var(--err)" : "var(--accent)"} opacity={0.5} pointerEvents="none" />
          );
        })()}

        {tool === "calibrate" && cal.map((p, i) => <Cross key={i} at={p} k={k} />)}
        {tool === "calibrate" && cal.length === 1 && hover && (
          <line x1={cal[0][0]} y1={-cal[0][1]} x2={hover[0]} y2={-hover[1]} stroke="var(--accent)" strokeWidth={2 * k} strokeDasharray={`${6 * k} ${4 * k}`} />
        )}
      </svg>

      {hint && <div className="hint">{hint}</div>}
      {compare && (
        <div className="compare-bar">
          <b>Comparing with {compare.label}</b>
          <span>{compare.diff.changes} change{compare.diff.changes === 1 ? "" : "s"}</span>
          <span className="legend"><Dot c="#2f8f5b" /> new or moved <Dot c="#d9970f" /> was here <Dot c={HEAT.low} /> removed</span>
          <button className="btn sm" onClick={() => setCompare(null)}>Close</button>
        </div>
      )}
      {levels.length > 1 && (
        <div className="level-chip">{levels[li]?.name ?? ""}{below ? ` · ${levels[li - 1].name} shown dashed` : ""}</div>
      )}
      <div className="hud">
        <span className="mono">{hover ? `${(hover[0] / 1000).toFixed(2)}, ${(hover[1] / 1000).toFixed(2)} m` : "—"}</span>
        <span className="faint">·</span>
        <span>Scroll to zoom · drag empty space to pan</span>
      </div>
      {heatmap && (
        <div className="hud hud-right">
          <Dot c={HEAT.high} /> sure <Dot c={HEAT.medium} /> check <Dot c={HEAT.low} /> guessed
        </div>
      )}
      {calOpen && cal.length === 2 && (
        <CalibrateModal
          measured={dist(cal[0], cal[1])}
          onCancel={() => {
            setCalOpen(false);
            setCal([]);
          }}
          onApply={(real) => {
            setCalOpen(false);
            void run("calibrate_scale", { a: cal[0], b: cal[1], real_mm: real }).then((ok) => {
              if (ok) {
                setCal([]);
                setTool("select");
                fitted.current = null;
              }
            });
          }}
        />
      )}
    </>
  );
}

// ---------------- pieces ----------------

function Grid({ vb }: { vb: VB }) {
  const step = vb.w > 60000 ? 5000 : 1000;
  const x0 = Math.floor(vb.x / step) * step;
  const y0 = Math.floor(vb.y / step) * step;
  const lines = [];
  for (let x = x0; x < vb.x + vb.w; x += step) lines.push(<line key={`x${x}`} x1={x} y1={vb.y} x2={x} y2={vb.y + vb.h} />);
  for (let y = y0; y < vb.y + vb.h; y += step) lines.push(<line key={`y${y}`} x1={vb.x} y1={y} x2={vb.x + vb.w} y2={y} />);
  return (
    <g stroke="#e9e4da" strokeWidth={vb.w / 1500} pointerEvents="none">
      {lines}
    </g>
  );
}

function RoomShape({ r, selected, k }: { r: Room; selected: boolean; k: number }) {
  const c = polygonCentroid(r.polygon);
  return (
    <g data-id={r.id} className="el room" style={{ cursor: "pointer" }}>
      <polygon points={poly(r.polygon)} fill={roomFill(r)} stroke={selected ? "var(--accent)" : "none"} strokeWidth={3 * k} />
      <text x={c[0]} y={-c[1]} textAnchor="middle" fontSize={13 * k} fontWeight={600} fill="#2b2925" pointerEvents="none"
        style={{ fontFamily: "var(--sans)" }}>
        {r.name}
      </text>
      <text x={c[0]} y={-c[1] + 16 * k} textAnchor="middle" fontSize={11 * k} fill="#7d786e" pointerEvents="none"
        style={{ fontFamily: "var(--mono)" }}>
        {r.area_m2.toFixed(1)} m²
      </text>
    </g>
  );
}

function WallShape({ w, b, k, selected, heat, hidden }: { w: Wall; b: Building; k: number; selected: boolean; heat: boolean; hidden: boolean }) {
  const fill = heat ? HEAT[confidenceLevel(w.confidence)] : selected ? "var(--accent)" : "#2b2925";
  return (
    <g data-id={w.id} className={`el wall${selected ? " on" : ""}`} style={{ cursor: selected ? "move" : "pointer" }} opacity={hidden ? 0.25 : 1}>
      {/* invisible hit band: at least 12 px wide whatever the zoom, so thin walls are easy to pick */}
      <line x1={w.start[0]} y1={-w.start[1]} x2={w.end[0]} y2={-w.end[1]} stroke="transparent" strokeWidth={Math.max(w.thickness, 12 * k)} />
      {wallSolidRanges(w, b.openings).map(([s0, s1], i) => (
        <polygon key={i} className="solid" points={poly(wallRect(w, s0, s1))} fill={fill} />
      ))}
    </g>
  );
}

function OpeningShape({ o, b, k, heat, selected, offset }: { o: Opening; b: Building; k: number; heat: boolean; selected: boolean; offset?: number }) {
  const w = b.walls.find((x) => x.id === o.wall_id);
  if (!w) return null;
  const { d, n } = wallFrame(w);
  const c = offset ?? o.offset;
  const s0 = c - o.width / 2;
  const s1 = c + o.width / 2;
  const P = (s: number, t: number): Point => add(add(w.start, mul(d, s)), mul(n, t));
  const stroke = heat
    ? HEAT[o.kind === "void" ? "medium" : confidenceLevel(o.confidence)]
    : selected
      ? "var(--accent)"
      : "#2b2925";
  const sw = (selected ? 2.2 : 1.4) * k;
  const h = w.thickness / 2;
  const hitT = Math.max(h, 8 * k);
  const sg = o.swing === "right" ? -1 : 1; // which side of the wall the leaf opens into
  const sh = o.hinge === "end" ? s1 : s0; // hinge jamb
  const sf = o.hinge === "end" ? s0 : s1; // free jamb
  const swing: Point[] = [];
  if (o.kind === "door") {
    const dir = o.hinge === "end" ? -1 : 1;
    for (let i = 0; i <= 8; i++) {
      const a = (i / 8) * (Math.PI / 2);
      swing.push(P(sh + dir * Math.cos(a) * o.width, sg * (h + Math.sin(a) * o.width)));
    }
    swing.push(P(sh, sg * h));
  }
  const leafEnd = P(sh, sg * (h + o.width));
  const arcStart = P(sf, sg * h);
  const hingePt = P(sh, sg * h);
  // SVG sweep flag from the turn direction on screen (y flipped)
  const cr = (arcStart[0] - hingePt[0]) * -(leafEnd[1] - hingePt[1]) - -(arcStart[1] - hingePt[1]) * (leafEnd[0] - hingePt[0]);
  const sweep = cr > 0 ? 1 : 0;
  return (
    <g data-id={o.id} className={`el opening${selected ? " on" : ""}`} style={{ cursor: "grab" }}>
      {/* hit areas first (transparent), drawing on top */}
      <polygon points={poly([P(s0, -hitT), P(s1, -hitT), P(s1, hitT), P(s0, hitT)])} fill="transparent" />
      {swing.length > 0 && <polygon points={poly(swing)} fill={selected ? "var(--accent-soft)" : "transparent"} opacity={0.6} />}
      <polygon points={poly(wallRect(w, s0, s1))} fill={selected ? "var(--accent-soft)" : "#fdfcf9"} />
      {o.kind === "door" && (
        <>
          <line x1={hingePt[0]} y1={-hingePt[1]} x2={leafEnd[0]} y2={-leafEnd[1]} stroke={stroke} strokeWidth={sw * 1.4} />
          <path d={`M ${S(arcStart)} A ${o.width} ${o.width} 0 0 ${sweep} ${S(leafEnd)}`}
            fill="none" stroke={stroke} strokeWidth={sw} strokeDasharray={`${4 * k} ${3 * k}`} />
        </>
      )}
      {o.kind === "window" &&
        [-h, 0, h].map((t) => (
          <line key={t} x1={P(s0, t)[0]} y1={-P(s0, t)[1]} x2={P(s1, t)[0]} y2={-P(s1, t)[1]} stroke={stroke} strokeWidth={sw} />
        ))}
      {o.kind === "void" && (
        <polygon points={poly(wallRect(w, s0, s1))} fill="none" stroke={stroke} strokeWidth={sw} strokeDasharray={`${5 * k} ${4 * k}`} />
      )}
    </g>
  );
}

function Dimension({ a, b, off, k }: { a: Point; b: Point; off: number; k: number }) {
  const d = unit(sub(b, a));
  const n = perp(d);
  const A = add(a, mul(n, off));
  const B = add(b, mul(n, off));
  const m = mul(add(A, B), 0.5);
  return (
    <g pointerEvents="none" stroke="var(--accent)" strokeWidth={1.2 * k}>
      <line x1={A[0]} y1={-A[1]} x2={B[0]} y2={-B[1]} />
      <line x1={a[0]} y1={-a[1]} x2={A[0]} y2={-A[1]} strokeDasharray={`${3 * k} ${3 * k}`} />
      <line x1={b[0]} y1={-b[1]} x2={B[0]} y2={-B[1]} strokeDasharray={`${3 * k} ${3 * k}`} />
      <Label at={m} text={fmtMm(dist(a, b))} k={k} />
    </g>
  );
}

function Label({ at, text, k }: { at: Point; text: string; k: number }) {
  const w = (text.length * 7 + 12) * k;
  return (
    <g pointerEvents="none" transform={`translate(${at[0]}, ${-at[1] - 14 * k})`}>
      <rect x={-w / 2} y={-10 * k} width={w} height={20 * k} rx={10 * k} fill="var(--ink)" stroke="none" />
      <text textAnchor="middle" y={4 * k} fontSize={11.5 * k} fill="#fff" stroke="none" style={{ fontFamily: "var(--mono)" }}>
        {text}
      </text>
    </g>
  );
}

function Cross({ at, k }: { at: Point; k: number }) {
  return (
    <g pointerEvents="none" stroke="var(--accent)" strokeWidth={1.5 * k}>
      <line x1={at[0] - 8 * k} y1={-at[1]} x2={at[0] + 8 * k} y2={-at[1]} />
      <line x1={at[0]} y1={-at[1] - 8 * k} x2={at[0]} y2={-at[1] + 8 * k} />
    </g>
  );
}

function Dot({ c }: { c: string }) {
  return <span style={{ width: 9, height: 9, borderRadius: 3, background: c, display: "inline-block" }} />;
}

function CalibrateModal({ measured, onApply, onCancel }: { measured: number; onApply: (mm: number) => void; onCancel: () => void }) {
  const [val, setVal] = useState(String(Math.round(measured)));
  const num = Number(val);
  const ok = Number.isFinite(num) && num >= 10;
  return (
    <div className="modal-back" onPointerDown={onCancel}>
      <form className="modal" onPointerDown={(e) => e.stopPropagation()}
        onSubmit={(e) => {
          e.preventDefault();
          if (ok) onApply(num);
        }}>
        <h3>Calibrate scale</h3>
        <p className="muted" style={{ margin: 0 }}>
          The two points are <b className="mono">{fmtMm(measured)}</b> apart on the drawing. What is the real distance?
        </p>
        <label className="field">
          <span className="label">Real distance</span>
          <span className="row">
            <input autoFocus inputMode="decimal" value={val} onChange={(e) => setVal(e.target.value)} />
            <span className="unit">mm</span>
          </span>
          {!ok && <span style={{ color: "var(--err)", fontSize: 12.5 }}>Enter a distance of at least 10 mm.</span>}
        </label>
        <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
          <button type="button" className="btn" onClick={onCancel}>Cancel</button>
          <button type="submit" className="btn primary" disabled={!ok}>Rescale plan</button>
        </div>
      </form>
    </div>
  );
}

/** Furniture in plan: footprint plus a simple architectural symbol by category. */
function FurnitureShape({ f, k, selected, cat }: { f: Furniture; k: number; selected: boolean; cat: string }) {
  const [W, D] = f.size;
  const L = (x: number, y: number): Point => furnitureLocal(f.position, f.rotation, [x, y]);
  const rect = (x0: number, y0: number, x1: number, y1: number) => poly([L(x0, y0), L(x1, y0), L(x1, y1), L(x0, y1)]);
  const line = (x0: number, y0: number, x1: number, y1: number, key: string) => {
    const a = L(x0, y0);
    const z = L(x1, y1);
    return <line key={key} x1={a[0]} y1={-a[1]} x2={z[0]} y2={-z[1]} />;
  };
  const circle = (x: number, y: number, r: number, key: string) => {
    const c = L(x, y);
    return <circle key={key} cx={c[0]} cy={-c[1]} r={r} />;
  };
  const glyph: React.ReactNode[] = [];
  const w2 = W / 2;
  const d2 = D / 2;
  if (cat === "bed") {
    const n = W >= 1400 ? 2 : 1;
    const pw = (W - 120 - (n - 1) * 60) / n;
    for (let i = 0; i < n; i++) {
      const x0 = -w2 + 60 + i * (pw + 60);
      glyph.push(<polygon key={`p${i}`} points={rect(x0, -d2 + 110, x0 + pw, -d2 + 470)} />);
    }
    glyph.push(line(-w2, d2 - 650, w2, d2 - 650, "fold"));
  } else if (cat === "seating") {
    glyph.push(<polygon key="back" points={rect(-w2, -d2, w2, -d2 + 220)} />);
    glyph.push(<polygon key="al" points={rect(-w2, -d2, -w2 + 180, d2)} />);
    glyph.push(<polygon key="ar" points={rect(w2 - 180, -d2, w2, d2)} />);
  } else if (cat === "dining") {
    const tw = W - 500;
    const td = D - 900;
    glyph.push(<polygon key="t" points={rect(-tw / 2, -td / 2, tw / 2, td / 2)} />);
    const per = Math.max(1, Math.round(tw / 650));
    for (let i = 0; i < per; i++) {
      const cx = -tw / 2 + (i + 0.5) * (tw / per);
      glyph.push(<polygon key={`a${i}`} points={rect(cx - 200, -td / 2 - 410, cx + 200, -td / 2 - 30)} />);
      glyph.push(<polygon key={`b${i}`} points={rect(cx - 200, td / 2 + 30, cx + 200, td / 2 + 410)} />);
    }
  } else if (cat === "kitchen") {
    glyph.push(line(-w2, d2 - 60, w2, d2 - 60, "edge"));
    if (f.asset === "counter_sink") glyph.push(<polygon key="s" points={rect(-380, -d2 + 120, 380, d2 - 90)} />);
    if (f.asset === "counter_hob") [[-170, -80], [170, -80], [-170, 120], [170, 120]].forEach(([x, y], i) => glyph.push(circle(x, y, 70, `h${i}`)));
  } else if (cat === "sanitary") {
    if (f.asset === "wc") {
      glyph.push(<polygon key="c" points={rect(-w2, -d2, w2, -d2 + 180)} />);
      glyph.push(circle(0, 40, w2 - 20, "bowl"));
    } else if (f.asset === "shower") {
      glyph.push(line(-w2, -d2, w2, d2, "x1"), line(-w2, d2, w2, -d2, "x2"));
    } else glyph.push(circle(0, 20, Math.min(W, D) / 2 - 70, "bowl"));
  } else if (cat === "storage" || cat === "appliance") {
    glyph.push(line(-w2, -d2, w2, d2, "diag"));
  } else if (cat === "decor") {
    glyph.push(circle(0, 0, Math.min(W, D) * 0.35, "leaf"));
  } else if (cat === "table") {
    glyph.push(<polygon key="in" points={rect(-w2 + 50, -d2 + 50, w2 - 50, d2 - 50)} />);
  }
  const auto = f.status === "inferred";
  return (
    <g data-id={f.id} className={`el furn${selected ? " on" : ""}`} style={{ cursor: "move" }}>
      <polygon points={poly(furnitureRect(f.position, f.size, f.rotation))} fill={selected ? "var(--accent-soft)" : "#fbfaf6"}
        stroke={selected ? "var(--accent)" : "#8f877a"} strokeWidth={(selected ? 2 : 1) * k}
        strokeDasharray={auto && !selected ? `${4 * k} ${2 * k}` : undefined} />
      <g fill="none" stroke={selected ? "var(--accent)" : "#a39b8e"} strokeWidth={0.9 * k} pointerEvents="none">
        {glyph}
      </g>
    </g>
  );
}

/** The plot: boundary, road side(s). */
function SiteShape({ site, k }: { site: NonNullable<Building["site"]>; k: number }) {
  const [ox, oy] = site.origin;
  const c: Point[] = [[ox, oy], [ox + site.width, oy], [ox + site.width, oy + site.depth], [ox, oy + site.depth]];
  const edge: Record<string, [Point, Point]> = { bottom: [c[0], c[1]], right: [c[1], c[2]], top: [c[3], c[2]], left: [c[0], c[3]] };
  return (
    <g pointerEvents="none">
      <polygon points={poly(c)} fill="none" stroke="#6f8f5a" strokeWidth={1.6 * k} strokeDasharray={`${10 * k} ${4 * k} ${2 * k} ${4 * k}`} />
      {site.road_sides.map((sd) => {
        const [a, z] = edge[sd];
        const m: Point = [(a[0] + z[0]) / 2, (a[1] + z[1]) / 2];
        const out: Point = { bottom: [0, -1], top: [0, 1], left: [-1, 0], right: [1, 0] }[sd] as Point;
        const at: Point = [m[0] + out[0] * 900, m[1] + out[1] * 900];
        return (
          <g key={sd}>
            <line x1={a[0] + out[0] * 400} y1={-(a[1] + out[1] * 400)} x2={z[0] + out[0] * 400} y2={-(z[1] + out[1] * 400)}
              stroke="#9aa39a" strokeWidth={6 * k} strokeOpacity={0.5} />
            <text x={at[0]} y={-at[1]} fontSize={11 * k} textAnchor="middle" fill="#5d665d"
              transform={sd === "left" || sd === "right" ? `rotate(-90 ${at[0]} ${-at[1]})` : undefined}>
              ROAD {(site.road_width / 1000).toFixed(1)} m
            </text>
          </g>
        );
      })}
    </g>
  );
}

/** A straight or dog-leg stair: outline, treads (and landing) and an arrow up the walking line. */
function StairShape({ st, k, selected }: { st: Stair; k: number; selected: boolean }) {
  const L = (x: number, y: number): Point => furnitureLocal(st.position, st.rotation, [x, y]);
  const col = selected ? "var(--accent)" : "#6f685c";
  const walk = stairWalk(st).map(([x, y]) => L(x, y));
  const tip = walk[walk.length - 1];
  const prev = walk[walk.length - 2];
  const len = Math.hypot(tip[0] - prev[0], tip[1] - prev[1]) || 1;
  const d: Point = [(tip[0] - prev[0]) / len, (tip[1] - prev[1]) / len];
  const a = 220;
  const head = [[tip[0] - d[0] * a - d[1] * a * 0.7, tip[1] - d[1] * a + d[0] * a * 0.7], tip,
    [tip[0] - d[0] * a + d[1] * a * 0.7, tip[1] - d[1] * a - d[0] * a * 0.7]] as Point[];
  return (
    <g data-id={st.id} className={`el stair${selected ? " on" : ""}`} style={{ cursor: "pointer" }}>
      <polygon points={poly(furnitureRect(st.position, [st.width, st.length, 0], st.rotation))}
        fill={selected ? "var(--accent-soft)" : "#f3efe7"} stroke={col} strokeWidth={(selected ? 2 : 1.2) * k} />
      <g stroke={col} strokeWidth={0.9 * k} pointerEvents="none" fill="none">
        {stairSteps(st).map(([x0, y0, x1, y1], i) => (
          <polygon key={i} points={poly([L(x0, y0), L(x1, y0), L(x1, y1), L(x0, y1)])} />
        ))}
        <polyline points={poly(walk)} strokeWidth={1.4 * k} />
        <polyline points={poly(head)} strokeWidth={1.4 * k} />
      </g>
    </g>
  );
}
