// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import React from "react";
import { AbsoluteFill, Easing, Img, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import house from "../public/data/house.json";

/** The look: an architect's drawing set. Warm drafting paper, ink, a faint blueprint grid, terracotta
 * (Indian brick and laterite) for emphasis, sage for "passes". Every scene is a numbered sheet. */
export const T = {
  paper: "#F3EEE4",
  paper2: "#E9E1D2",
  card: "#FBF8F1",
  ink: "#1E2422",
  ink2: "#505954",
  ink3: "#8A8F88",
  blue: "#2C5B74",
  grid: "rgba(44,91,116,0.09)",
  gridMajor: "rgba(44,91,116,0.16)",
  terra: "#D2552B",
  laterite: "#9A3A20",
  sage: "#6F8A62",
  gold: "#C99A3B",
  serif: '"Iowan Old Style", "Palatino", Georgia, serif',
  sans: '"Avenir Next", "Avenir", "Helvetica Neue", Arial, sans-serif',
  mono: '"SF Mono", Menlo, Monaco, monospace',
};

/** Frames in the current scene (useVideoConfig gives the whole film's length). */
export const SceneLen = React.createContext(0);
export const useLen = () => {
  const whole = useVideoConfig().durationInFrames;
  return React.useContext(SceneLen) || whole;
};

export const ease = Easing.bezier(0.22, 1, 0.36, 1);

export const useIn = (delay = 0, dur = 18) => {
  const f = useCurrentFrame();
  return interpolate(f - delay, [0, dur], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: ease });
};

export const usePop = (delay = 0) => {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  return spring({ frame: f - delay, fps, config: { damping: 200, mass: 0.7 } });
};

/** Drafting paper: grid, registration marks, a soft vignette. */
export const Paper: React.FC<{ children?: React.ReactNode; dark?: boolean }> = ({ children, dark }) => {
  const f = useCurrentFrame();
  const drift = (f * 0.15) % 120;
  return (
    <AbsoluteFill style={{ background: dark ? "#1B2120" : T.paper, color: dark ? "#F3EEE4" : T.ink, fontFamily: T.sans }}>
      <AbsoluteFill
        style={{
          backgroundImage: `linear-gradient(${dark ? "rgba(243,238,228,.05)" : T.grid} 1px, transparent 1px), linear-gradient(90deg, ${dark ? "rgba(243,238,228,.05)" : T.grid} 1px, transparent 1px), linear-gradient(${dark ? "rgba(243,238,228,.08)" : T.gridMajor} 1px, transparent 1px), linear-gradient(90deg, ${dark ? "rgba(243,238,228,.08)" : T.gridMajor} 1px, transparent 1px)`,
          backgroundSize: "24px 24px, 24px 24px, 120px 120px, 120px 120px",
          backgroundPosition: `${drift}px ${drift * 0.5}px`,
        }}
      />
      <AbsoluteFill style={{ background: dark ? "radial-gradient(120% 90% at 50% 40%, transparent 50%, rgba(0,0,0,.35))" : "radial-gradient(120% 90% at 50% 40%, transparent 55%, rgba(120,95,60,.13))" }} />
      {children}
    </AbsoluteFill>
  );
};

/** A sheet of the drawing set: border, registration marks and a title block with the sheet number. */
export const Sheet: React.FC<{ no: string; title: string; children?: React.ReactNode; dark?: boolean }> = ({ no, title, children, dark }) => {
  const a = useIn(0, 20);
  const line = dark ? "rgba(243,238,228,.35)" : "rgba(30,36,34,.35)";
  return (
    <Paper dark={dark}>
      <div style={{ position: "absolute", inset: 28, border: `1.5px solid ${line}`, opacity: a }} />
      {[[28, 28], [1892, 28], [28, 1052], [1892, 1052]].map(([x, y], i) => (
        <div key={i} style={{ position: "absolute", left: x - 10, top: y - 10, width: 20, height: 20, opacity: a }}>
          <div style={{ position: "absolute", left: 9, top: 0, width: 1.5, height: 20, background: line }} />
          <div style={{ position: "absolute", left: 0, top: 9, width: 20, height: 1.5, background: line }} />
        </div>
      ))}
      <div style={{ position: "absolute", right: 28, bottom: 28, display: "flex", border: `1.5px solid ${line}`, borderRight: 0, borderBottom: 0,
        fontFamily: T.mono, fontSize: 15, letterSpacing: "0.08em", color: dark ? "rgba(243,238,228,.8)" : T.ink2, opacity: a, background: dark ? "rgba(27,33,32,.9)" : "rgba(243,238,228,.92)" }}>
        <div style={{ padding: "9px 16px", borderRight: `1.5px solid ${line}` }}>CIVILPLAN</div>
        <div style={{ padding: "9px 16px", borderRight: `1.5px solid ${line}`, minWidth: 260 }}>{title.toUpperCase()}</div>
        <div style={{ padding: "9px 16px", color: T.terra, fontWeight: 700 }}>{no}</div>
      </div>
      {children}
    </Paper>
  );
};

/** Kicker (mono, terracotta) and a serif headline that rises in. */
export const Heading: React.FC<{ kicker: string; title: React.ReactNode; sub?: React.ReactNode; x?: number; y?: number; w?: number; size?: number; dark?: boolean }> = ({ kicker, title, sub, x = 96, y = 92, w = 760, size = 66, dark }) => {
  const a = useIn(4, 22);
  const b = useIn(10, 24);
  const c = useIn(18, 24);
  return (
    <div style={{ position: "absolute", left: x, top: y, width: w }}>
      <div style={{ fontFamily: T.mono, fontSize: 19, letterSpacing: "0.16em", color: T.terra, fontWeight: 600, opacity: a, transform: `translateY(${(1 - a) * 12}px)` }}>{kicker.toUpperCase()}</div>
      <div style={{ fontFamily: T.serif, fontSize: size, lineHeight: 1.08, marginTop: 16, color: dark ? "#F7F2E8" : T.ink, opacity: b, transform: `translateY(${(1 - b) * 22}px)`, letterSpacing: "-0.01em" }}>{title}</div>
      {sub && <div style={{ fontSize: 27, lineHeight: 1.45, marginTop: 22, color: dark ? "rgba(247,242,232,.78)" : T.ink2, opacity: c, transform: `translateY(${(1 - c) * 16}px)` }}>{sub}</div>}
    </div>
  );
};

/** A Mac window with an app screenshot; optional slow zoom towards a focus point (0..1). */
export const Window: React.FC<{ src: string; x: number; y: number; w: number; delay?: number; zoom?: [number, number, number]; crop?: [number, number, number, number]; shadow?: boolean }> = ({ src, x, y, w, delay = 6, zoom, crop, shadow = true }) => {
  const f = useCurrentFrame();
  const durationInFrames = useLen();
  const p = usePop(delay);
  // crop: the part of the 1920x1080 screenshot to show [x, y, w, h]
  const [cx, cy, cw, ch] = crop ?? [0, 0, 1920, 1080];
  const h = (w * ch) / cw;
  const k = zoom ? interpolate(f, [delay, durationInFrames], [1, zoom[2]], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.inOut(Easing.quad) }) : 1;
  const imgW = (1920 / cw) * w;
  return (
    <div style={{ position: "absolute", left: x, top: y + (1 - p) * 40, width: w, opacity: p, borderRadius: 14, overflow: "hidden",
      boxShadow: shadow ? "0 30px 70px rgba(60,45,25,.22), 0 6px 18px rgba(60,45,25,.14)" : undefined, border: "1px solid rgba(30,36,34,.18)", background: "#fff" }}>
      <div style={{ height: 30, background: "#ECE6DA", display: "flex", alignItems: "center", gap: 8, paddingLeft: 14, borderBottom: "1px solid rgba(30,36,34,.1)" }}>
        {["#E0705A", "#E5B652", "#7FB36A"].map((c) => <div key={c} style={{ width: 11, height: 11, borderRadius: 6, background: c }} />)}
      </div>
      <div style={{ width: w, height: h, overflow: "hidden", position: "relative" }}>
        <Img src={staticFile(src)} style={{ position: "absolute", width: imgW, left: -(cx / cw) * w, top: -(cy / ch) * h,
          transformOrigin: zoom ? `${zoom[0] * 100}% ${zoom[1] * 100}%` : "50% 50%", transform: `scale(${k})` }} />
      </div>
    </div>
  );
};

/** A framed picture (render, sheet) with a caption tag. */
export const Frame: React.FC<{ src: string; x: number; y: number; w: number; h: number; delay?: number; label?: string; fit?: "cover" | "contain"; drift?: number }> = ({ src, x, y, w, h, delay = 6, label, fit = "cover", drift = 1.06 }) => {
  const f = useCurrentFrame();
  const durationInFrames = useLen();
  const p = usePop(delay);
  const k = interpolate(f, [delay, durationInFrames], [1, drift], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return (
    <div style={{ position: "absolute", left: x, top: y + (1 - p) * 30, width: w, height: h, opacity: p, borderRadius: 10, overflow: "hidden",
      boxShadow: "0 24px 60px rgba(60,45,25,.22)", border: "6px solid #FBF8F1", background: "#fff" }}>
      <Img src={staticFile(src)} style={{ width: "100%", height: "100%", objectFit: fit, transform: `scale(${k})` }} />
      {label && (
        <div style={{ position: "absolute", left: 14, bottom: 14, fontFamily: T.mono, fontSize: 16, letterSpacing: "0.08em", padding: "6px 12px",
          background: "rgba(30,36,34,.78)", color: "#F3EEE4", borderRadius: 6 }}>{label.toUpperCase()}</div>
      )}
    </div>
  );
};

/** Dimension-line callout: a terracotta line with ticks and a mono label. */
export const Dim: React.FC<{ x: number; y: number; len: number; label: string; delay?: number; vertical?: boolean }> = ({ x, y, len, label, delay = 20, vertical }) => {
  const a = useIn(delay, 20);
  const L = len * a;
  return (
    <div style={{ position: "absolute", left: x, top: y }}>
      <div style={{ position: "absolute", left: 0, top: 0, width: vertical ? 2 : L, height: vertical ? L : 2, background: T.terra }} />
      {[0, 1].map((i) => (
        <div key={i} style={{ position: "absolute", left: vertical ? -8 : i * L - 1, top: vertical ? i * L - 1 : -8, width: vertical ? 18 : 2, height: vertical ? 2 : 18, background: T.terra, transform: "rotate(45deg)" }} />
      ))}
      <div style={{ position: "absolute", left: vertical ? 16 : L / 2, top: vertical ? L / 2 : -38, transform: vertical ? "translateY(-50%)" : "translateX(-50%)", whiteSpace: "nowrap",
        fontFamily: T.mono, fontSize: 18, color: T.terra, fontWeight: 600, opacity: a, background: T.paper, padding: "2px 8px" }}>{label}</div>
    </div>
  );
};

/** A row of short facts, each popping in. */
export const Chips: React.FC<{ items: string[]; x: number; y: number; delay?: number; w?: number; tone?: "ink" | "terra" | "sage" }> = ({ items, x, y, delay = 24, w = 760, tone = "ink" }) => {
  const f = useCurrentFrame();
  const col = tone === "terra" ? T.terra : tone === "sage" ? T.sage : T.ink;
  return (
    <div style={{ position: "absolute", left: x, top: y, width: w, display: "flex", flexWrap: "wrap", gap: 12 }}>
      {items.map((t, i) => {
        const a = interpolate(f - delay - i * 5, [0, 14], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: ease });
        return (
          <div key={t} style={{ opacity: a, transform: `translateY(${(1 - a) * 10}px)`, border: `1.5px solid ${col}`, color: col, borderRadius: 999,
            padding: "9px 18px", fontSize: 22, fontWeight: 600, background: "rgba(251,248,241,.85)" }}>{t}</div>
        );
      })}
    </div>
  );
};

/** A numbered list of points that reveal one by one. */
export const Points: React.FC<{ items: [string, string][]; x: number; y: number; w?: number; delay?: number; step?: number }> = ({ items, x, y, w = 700, delay = 26, step = 9 }) => {
  const f = useCurrentFrame();
  return (
    <div style={{ position: "absolute", left: x, top: y, width: w, display: "flex", flexDirection: "column", gap: 20 }}>
      {items.map(([a, b], i) => {
        const t = interpolate(f - delay - i * step, [0, 16], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: ease });
        return (
          <div key={a} style={{ display: "flex", gap: 18, opacity: t, transform: `translateX(${(1 - t) * -16}px)` }}>
            <div style={{ fontFamily: T.mono, fontSize: 18, color: T.terra, fontWeight: 700, paddingTop: 6, minWidth: 34 }}>{String(i + 1).padStart(2, "0")}</div>
            <div>
              <div style={{ fontSize: 28, fontWeight: 600, color: T.ink }}>{a}</div>
              <div style={{ fontSize: 21, color: T.ink2, marginTop: 4, lineHeight: 1.4 }}>{b}</div>
            </div>
          </div>
        );
      })}
    </div>
  );
};

/** A big number with a label, counting up. */
export const Stat: React.FC<{ value: number; prefix?: string; suffix?: string; label: string; x: number; y: number; delay?: number; decimals?: number; color?: string; locale?: string }> = ({ value, prefix = "", suffix = "", label, x, y, delay = 20, decimals = 0, color = T.ink, locale = "en-IN" }) => {
  const a = useIn(delay, 40);
  const v = value * a;
  return (
    <div style={{ position: "absolute", left: x, top: y, opacity: Math.min(1, a * 2) }}>
      <div style={{ fontFamily: T.serif, fontSize: 84, color, lineHeight: 1 }}>{prefix}{v.toLocaleString(locale, { maximumFractionDigits: decimals, minimumFractionDigits: decimals })}{suffix}</div>
      <div style={{ fontFamily: T.mono, fontSize: 18, letterSpacing: "0.12em", color: T.ink2, marginTop: 12 }}>{label.toUpperCase()}</div>
    </div>
  );
};

type P = [number, number];
const H = house as unknown as {
  walls: { level: string; start: P; end: P; t: number }[];
  rooms: { level: string; name: string; polygon: P[]; area: number }[];
  site: { width: number; depth: number; origin: P } | null;
};

/** The real generated house, drawn line by line like a pen plotter, then filled with its rooms. */
export const DrawnPlan: React.FC<{ level?: string; x: number; y: number; w: number; start?: number; dur?: number; labels?: boolean; color?: string; fill?: boolean }> = ({ level = "L0", x, y, w, start = 0, dur = 70, labels = true, color = T.ink, fill = true }) => {
  const f = useCurrentFrame();
  const walls = H.walls.filter((q) => q.level === level);
  const rooms = H.rooms.filter((q) => q.level === level);
  const xs = walls.flatMap((q) => [q.start[0], q.end[0]]);
  const ys = walls.flatMap((q) => [q.start[1], q.end[1]]);
  const x0 = Math.min(...xs) - 400, x1 = Math.max(...xs) + 400, y0 = Math.min(...ys) - 400, y1 = Math.max(...ys) + 400;
  const h = (w * (y1 - y0)) / (x1 - x0);
  const T_ = (p: P) => [((p[0] - x0) / (x1 - x0)) * w, ((y1 - p[1]) / (y1 - y0)) * h];
  const prog = interpolate(f - start, [0, dur], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.inOut(Easing.cubic) });
  const roomA = interpolate(f - start - dur * 0.75, [0, 25], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const tints = ["#F1E3CF", "#E6EDE3", "#EFE6DA", "#E3EAF0", "#F3E9DD", "#E9E4D6"];
  return (
    <svg style={{ position: "absolute", left: x, top: y, overflow: "visible" }} width={w} height={h}>
      {fill && rooms.map((r, i) => (
        <polygon key={r.name + i} points={r.polygon.map((p) => T_(p).join(",")).join(" ")} fill={/toilet|bath/i.test(r.name) ? "#DCE8EE" : tints[i % tints.length]} opacity={roomA * 0.95} />
      ))}
      {walls.map((q, i) => {
        const [ax, ay] = T_(q.start), [bx, by] = T_(q.end);
        const len = Math.hypot(bx - ax, by - ay);
        const local = Math.min(1, Math.max(0, prog * walls.length * 0.55 - i * 0.55 + 1));
        return <line key={i} x1={ax} y1={ay} x2={bx} y2={by} stroke={color} strokeWidth={Math.max(2, (q.t / (x1 - x0)) * w)} strokeLinecap="square"
          strokeDasharray={len} strokeDashoffset={len * (1 - local)} />;
      })}
      {labels && rooms.filter((r) => r.area > 3).map((r, i) => {
        const cx = r.polygon.reduce((s, p) => s + p[0], 0) / r.polygon.length;
        const cy = r.polygon.reduce((s, p) => s + p[1], 0) / r.polygon.length;
        const [tx, ty] = T_([cx, cy]);
        return <text key={i} x={tx} y={ty} textAnchor="middle" fontFamily={T.mono} fontSize={Math.max(11, w / 52)} fill={T.ink2} opacity={roomA}>{r.name.toUpperCase()}</text>;
      })}
    </svg>
  );
};
