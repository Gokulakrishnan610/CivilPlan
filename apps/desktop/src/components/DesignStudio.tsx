// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import { useEffect, useMemo, useState } from "react";
import { api } from "../lib/api";
import { useStore } from "../lib/store";
import type { Brief, Building, DesignOption, Facade } from "../lib/types";
import { Icon } from "./Icon";

const FT = 304.8;
const FACINGS = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"];

const DEFAULT: Brief = {
  plot_w: 30 * FT, plot_d: 40 * FT, facing: "east", bhk: 2, floors: 1, vastu: true, parking: true, pooja: true,
  study: false, style: "warm_modern", facade: "contemporary_indian", name: "", bylaw_pack: "sample_residential",
  setbacks: null,
};

/** Prompt-to-plan: describe the house, get several layouts side by side, keep the ones you like. */
export function DesignStudio({ onClose }: { onClose: () => void }) {
  const { openProject, loadProjects, notify, catalogue, loadCatalogue } = useStore();
  const [text, setText] = useState("30x40 east facing 2BHK with pooja room and car parking");
  const [brief, setBrief] = useState<Brief>(DEFAULT);
  const [understood, setUnderstood] = useState<string[]>([]);
  const [aiNote, setAiNote] = useState<string | null>(null);
  const [unit, setUnit] = useState<"ft" | "m">("ft");
  const [facades, setFacades] = useState<Facade[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [result, setResult] = useState<{ token: string; options: DesignOption[] } | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [rules, setRules] = useState<{ front: number; rear: number; side: number; tier: string | null } | null>(null);

  useEffect(() => {
    api.facades().then(setFacades, () => undefined);
    if (!catalogue) void loadCatalogue();
  }, [catalogue, loadCatalogue]);

  useEffect(() => {
    let live = true;
    api.setbacks(brief.plot_w, brief.bylaw_pack).then((r) => live && setRules(r), () => undefined);
    return () => {
      live = false;
    };
  }, [brief.plot_w, brief.bylaw_pack]);

  const k = unit === "ft" ? FT : 1000;
  const set = (patch: Partial<Brief>) => setBrief((b) => ({ ...b, ...patch }));

  const read = async () => {
    setBusy("Reading the brief…");
    try {
      const r = await api.parseBrief(text, brief);
      setBrief(r.brief);
      setUnderstood(r.understood);
      setAiNote(r.ai);
      if (/\d\s*(m|mt|metre|meter)\b/i.test(text)) setUnit("m");
      return r.brief;
    } catch (e) {
      notify(e instanceof Error ? e.message : String(e), "error");
      return null;
    } finally {
      setBusy(null);
    }
  };

  const generate = async (b?: Brief | null) => {
    const use = b ?? brief;
    setBusy("Laying out options…");
    setResult(null);
    try {
      const r = await api.generate(use, 4);
      setResult({ token: r.token, options: r.options });
      setPicked([r.options[0].key]);
    } catch (e) {
      notify(e instanceof Error ? e.message : String(e), "error");
    } finally {
      setBusy(null);
    }
  };

  const create = async () => {
    if (!result || !picked.length) return;
    setBusy("Creating the project…");
    try {
      const order = result.options.map((o) => o.key).filter((x) => picked.includes(x));
      const r = await api.createDesign(result.token, order, brief.name || undefined);
      await loadProjects();
      notify(order.length > 1 ? `Created the project and ${order.length - 1} option${order.length > 2 ? "s" : ""} to compare.` : "Project created.");
      onClose();
      await openProject(r.project.id);
    } catch (e) {
      notify(e instanceof Error ? e.message : String(e), "error");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="studio design-studio">
      <header className="studio-head">
        <div>
          <div className="label">AI design</div>
          <h2>Design a house from a brief</h2>
          <p className="muted">
            Describe the plot and what the family needs. CivilPlan lays out several plans that respect setbacks, room sizes,
            daylight and (if you want) Vastu, ready to edit, check, estimate and render.
          </p>
        </div>
        <button className="icon-btn" aria-label="Close" onClick={onClose}><Icon name="close" /></button>
      </header>

      <div className="studio-brief card">
        <label className="prompt">
          <span className="label">Describe it</span>
          <textarea rows={2} value={text} onChange={(e) => setText(e.target.value)}
            placeholder="e.g. 40x60 north facing 3BHK G+1 with pooja, study and car parking"
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) void read().then((b) => b && generate(b));
            }} />
        </label>
        <div className="row">
          <button className="btn" onClick={() => void read()}>Read brief</button>
          <button className="btn primary" disabled={!!busy} onClick={() => void read().then((b) => b && generate(b))}>
            <Icon name="sparkle" size={15} /> Generate plans
          </button>
          {understood.length > 0 && <span className="faint small">Understood: {understood.join(" · ")}</span>}
          {aiNote && <span className="faint small" title={aiNote}>· {aiNote.length > 90 ? aiNote.slice(0, 90) + "…" : aiNote}</span>}
        </div>

        <div className="brief-grid">
          <label>Plot width (road side)
            <span className="with-unit">
              <input inputMode="decimal" value={+(brief.plot_w / k).toFixed(1)}
                onChange={(e) => Number(e.target.value) > 0 && set({ plot_w: Number(e.target.value) * k })} />
              <button className="unit" onClick={() => setUnit(unit === "ft" ? "m" : "ft")}>{unit}</button>
            </span>
          </label>
          <label>Plot depth
            <span className="with-unit">
              <input inputMode="decimal" value={+(brief.plot_d / k).toFixed(1)}
                onChange={(e) => Number(e.target.value) > 0 && set({ plot_d: Number(e.target.value) * k })} />
              <button className="unit" onClick={() => setUnit(unit === "ft" ? "m" : "ft")}>{unit}</button>
            </span>
          </label>
          <label>Facing (road)
            <select value={brief.facing} onChange={(e) => set({ facing: e.target.value })}>
              {FACINGS.map((f) => <option key={f} value={f}>{f}</option>)}
            </select>
          </label>
          <label>Bedrooms
            <div className="seg">
              {[1, 2, 3, 4].map((n) => (
                <button key={n} className={brief.bhk === n ? "on" : ""} onClick={() => set({ bhk: n })}>{n} BHK</button>
              ))}
            </div>
          </label>
          <label>Floors
            <div className="seg">
              <button className={brief.floors === 1 ? "on" : ""} onClick={() => set({ floors: 1 })}>Ground</button>
              <button className={brief.floors === 2 ? "on" : ""} onClick={() => set({ floors: 2 })}>G + 1</button>
            </div>
          </label>
          <div className="checks-row">
            {(["vastu", "parking", "pooja", "study"] as const).map((f) => (
              <label key={f} className="check">
                <input type="checkbox" checked={brief[f]} onChange={(e) => set({ [f]: e.target.checked })} />
                {{ vastu: "Vastu", parking: "Car parking", pooja: "Pooja room", study: "Study" }[f]}
              </label>
            ))}
          </div>
          <label>Outside look
            <select value={brief.facade} onChange={(e) => set({ facade: e.target.value })}>
              {facades.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
            </select>
          </label>
          <div className="setbacks">
            <span className="lbl">Setbacks (m)</span>
            {(["front", "rear", "side"] as const).map((key) => (
              <label key={key} className="sb">
                {key}
                <input inputMode="decimal" placeholder={rules ? String(rules[key]) : ""}
                  value={brief.setbacks?.[key] ?? ""}
                  onChange={(e) => {
                    const t = e.target.value.trim();
                    const next = { ...(brief.setbacks ?? {}) } as Record<string, number | undefined>;
                    if (t === "" || !Number.isFinite(Number(t))) delete next[key];
                    else next[key] = Number(t);
                    set({ setbacks: Object.keys(next).length ? next : null });
                  }} />
              </label>
            ))}
            <span className="faint small">
              {brief.setbacks ? "Your setbacks. Clear a box to use the rule." : `From the sample rules${rules?.tier ? ` for ${rules.tier}` : ""}: type your authority's values to override.`}
            </span>
          </div>
          <label>Interior style
            <select value={brief.style} onChange={(e) => set({ style: e.target.value })}>
              {(catalogue?.styles ?? []).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </label>
        </div>
      </div>

      {busy && <div className="studio-busy"><span className="spinner" /> {busy}</div>}

      {result && (
        <>
          <div className="section-title">
            <div className="label">{result.options.length} options · pick the ones to keep</div>
            <div className="row">
              <span className="faint small">The first one you pick becomes the project; the others are kept as options to compare.</span>
              <button className="btn primary" disabled={!picked.length || !!busy} onClick={() => void create()}>
                Create project{picked.length > 1 ? ` + ${picked.length - 1} option${picked.length > 2 ? "s" : ""}` : ""}
              </button>
            </div>
          </div>
          <div className="options">
            {result.options.map((o) => {
              const on = picked.includes(o.key);
              return (
                <div key={o.key} className={`option card ${on ? "on" : ""}`} role="button" tabIndex={0}
                  onClick={() => setPicked(on ? picked.filter((x) => x !== o.key) : [...picked, o.key])}
                  onKeyDown={(e) => e.key === " " && setPicked(on ? picked.filter((x) => x !== o.key) : [...picked, o.key])}>
                  <div className="option-head">
                    <b>Option {o.key}</b>
                    <input type="checkbox" readOnly checked={on} aria-label={`Keep option ${o.key}`} />
                  </div>
                  <MiniPlan b={o.building} />
                  <div className="stats">
                    <span>{o.summary.carpet_m2} m² carpet</span>
                    <span>{o.summary.footprint}</span>
                    {o.summary.vastu !== null && <span>Vastu {o.summary.vastu}/100</span>}
                  </div>
                  {o.summary.why.length > 0 && <div className="faint small">{o.summary.why.join(" · ")}</div>}
                  <details onClick={(e) => e.stopPropagation()}>
                    <summary className="small">Rooms ({o.summary.rooms.length})</summary>
                    <table className="mini-table">
                      <tbody>
                        {o.summary.rooms.map((r, i) => (
                          <tr key={i}><td>{r.name}{o.summary.floors > 1 && <span className="faint"> · {r.level}</span>}</td>
                            <td className="num">{r.area_m2.toFixed(1)} m²</td></tr>
                        ))}
                      </tbody>
                    </table>
                  </details>
                  {o.summary.notes.length > 0 && (
                    <ul className="notes">{o.summary.notes.map((n) => <li key={n}>{n}</li>)}</ul>
                  )}
                </div>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}

/** Small plan drawing of every floor of a building: rooms, walls, openings, the plot. */
export function MiniPlan({ b }: { b: Building }) {
  const levels = useMemo(() => [...b.levels].sort((x, y) => x.elevation - y.elevation), [b.levels]);
  const site = b.site;
  const xs = b.walls.flatMap((w) => [w.start[0], w.end[0]]);
  const ys = b.walls.flatMap((w) => [w.start[1], w.end[1]]);
  // frame the house (with a little of the plot around it), not the whole plot
  const pad = 1500;
  const [x0, y0, x1, y1] = [Math.min(...xs) - pad, Math.min(...ys) - pad, Math.max(...xs) + pad, Math.max(...ys) + pad];
  const W = x1 - x0, H = y1 - y0, gap = W * 0.08;
  const total = levels.length * W + (levels.length - 1) * gap;
  return (
    <svg className="miniplan" overflow="hidden" viewBox={`${-300} ${-300} ${total + 600} ${H + 900}`} role="img" aria-label="Plan">
      {levels.map((lv, i) => {
        const ox = i * (W + gap);
        const T = (p: [number, number]) => [ox + p[0] - x0, y1 - p[1]] as const;
        return (
          <g key={lv.id}>
            {site && <rect x={ox + site.origin[0] - x0} y={y1 - site.origin[1] - site.depth} width={site.width} height={site.depth}
              fill="none" stroke="#9bbf8a" strokeWidth={40} strokeDasharray="200 120" />}
            {b.rooms.filter((r) => r.level === lv.id).map((r) => (
              <polygon key={r.id} points={r.polygon.map((p) => T(p).join(",")).join(" ")}
                fill={/toilet|bath|dress/i.test(r.name) ? "#e6eef6" : /porch|sit-out|balcony/i.test(r.name) ? "#f1efe8" : "#fbf8f2"} />
            ))}
            {b.walls.filter((w) => w.level === lv.id).map((w) => {
              const [ax, ay] = T(w.start), [bx, by] = T(w.end);
              return <line key={w.id} x1={ax} y1={ay} x2={bx} y2={by} stroke="#2b2b2b" strokeWidth={w.thickness} strokeLinecap="square" />;
            })}
            {b.openings.map((o) => {
              const w = b.walls.find((x) => x.id === o.wall_id);
              if (!w || w.level !== lv.id) return null;
              const L = Math.hypot(w.end[0] - w.start[0], w.end[1] - w.start[1]);
              const d = [(w.end[0] - w.start[0]) / L, (w.end[1] - w.start[1]) / L];
              const a = T([w.start[0] + d[0] * (o.offset - o.width / 2), w.start[1] + d[1] * (o.offset - o.width / 2)]);
              const z = T([w.start[0] + d[0] * (o.offset + o.width / 2), w.start[1] + d[1] * (o.offset + o.width / 2)]);
              return <line key={o.id} x1={a[0]} y1={a[1]} x2={z[0]} y2={z[1]} strokeWidth={w.thickness + 20}
                stroke={o.kind === "window" ? "#7fb3e0" : "#fbf8f2"} />;
            })}
            {b.rooms.filter((r) => r.level === lv.id).map((r) => {
              const cx = r.polygon.reduce((s, p) => s + p[0], 0) / r.polygon.length;
              const cy = r.polygon.reduce((s, p) => s + p[1], 0) / r.polygon.length;
              const [tx, ty] = T([cx, cy]);
              return <text key={r.id} x={tx} y={ty} fontSize={W / 26} textAnchor="middle" fill="#444">{r.name.replace("bedroom", "bed")}</text>;
            })}
            {levels.length > 1 && <text x={ox + W / 2} y={H + 600} fontSize={W / 18} textAnchor="middle" fill="#777">{lv.name}</text>}
          </g>
        );
      })}
    </svg>
  );
}
