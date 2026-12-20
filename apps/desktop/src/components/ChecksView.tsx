// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useStore } from "../lib/store";
import type { CheckItem, Checks } from "../lib/types";

const DIRS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];

/** Building-rule checklist and the optional Vastu view. */
export default function ChecksView() {
  const { building, run, notify, select, setView, setLevel } = useStore();
  const b = building!;
  const [c, setC] = useState<Checks | null>(null);
  const [packs, setPacks] = useState<{ id: string; name: string }[]>([]);
  const [showRules, setShowRules] = useState(false);

  useEffect(() => {
    let live = true;
    api.checks(b.id).then((x) => live && setC(x), (e) => notify(String(e.message ?? e), "error"));
    return () => {
      live = false;
    };
  }, [b.id, b.revision, notify]);
  useEffect(() => {
    api.bylawPacks().then((r) => setPacks(r.packs), () => undefined);
  }, []);

  if (!c) return <div className="loading3d">Checking…</div>;
  const show = (i: CheckItem) => {
    const id = i.element_ids[0];
    if (!id) return;
    const lv = b.levels.find((l) => l.name === i.level);
    if (lv) setLevel(lv.id);
    setView("plan");
    select(id);
  };
  const groups = [...new Set(c.bylaws.items.map((i) => i.group))];
  const vastu = c.vastu.enabled ? c.vastu : null;

  return (
    <div className="doc-view">
      <header className="doc-head">
        <div>
          <h2>Checks</h2>
          <p className="faint">{c.bylaws.disclaimer}</p>
        </div>
        <div className="doc-total">
          <span className="faint">Building rules</span>
          <b>
            <span className="ok">{c.bylaws.counts.pass} pass</span> · <span className="bad">{c.bylaws.counts.fail} to fix</span>
          </b>
          {c.bylaws.counts.na > 0 && <span className="faint">{c.bylaws.counts.na} need plot details</span>}
        </div>
      </header>

      <div className="doc-bar">
        <label>
          Rule pack
          <select value={b.checks.bylaw_pack} onChange={(e) => void run("set_checks", { bylaw_pack: e.target.value })}>
            {packs.map((p) => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
          </select>
        </label>
        <button className="btn sm ghost" onClick={() => setShowRules(!showRules)}>{showRules ? "Hide" : "Edit"} rule values</button>
        <div className="spacer" />
        <label className="check">
          <input type="checkbox" checked={b.checks.vastu} onChange={(e) => void run("set_checks", { vastu: e.target.checked })} /> Vastu
        </label>
      </div>
      <p className="note">{c.bylaws.note}</p>
      {!b.site && (
        <p className="note warn">Set the plot (size, road side, north) in the Project tab on the right to check setbacks, coverage and FSI.</p>
      )}

      {showRules && (
        <div className="rule-grid">
          {c.bylaws.values.map((v) => (
            <label key={v.key} className={v.yours ? "yours" : ""}>
              <span>{v.label}</span>
              <input defaultValue={v.value} inputMode="decimal" key={`${v.key}-${v.value}`}
                onBlur={(e) => {
                  const t = e.target.value.trim();
                  if (t === String(v.value)) return;
                  void run("set_checks", { values: { [v.key]: t === "" ? null : Number(t) } });
                }} />
            </label>
          ))}
        </div>
      )}

      {groups.map((g) => (
        <section key={g}>
          <h3>{g}</h3>
          <table className="doc-table checks">
            <tbody>
              {c.bylaws.items.filter((i) => i.group === g).map((i, k) => (
                <tr key={k} className={i.status} onClick={() => show(i)} style={{ cursor: i.element_ids.length ? "pointer" : undefined }}>
                  <td className="st">{i.status === "pass" ? "✓" : i.status === "fail" ? "✕" : "–"}</td>
                  <td>
                    {i.title}
                    {i.level && b.levels.length > 1 && <span className="code">{i.level}</span>}
                    {i.note && <div className="faint small">{i.note}</div>}
                  </td>
                  <td className="faint">{i.required}</td>
                  <td className="num">{i.actual}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ))}

      {vastu && (
        <section>
          <h3>
            Vastu {vastu.score !== null && <span className="score">{vastu.score}/100</span>}
          </h3>
          <p className="note">{vastu.note}</p>
          <div className="vastu">
            <Compass north={vastu.north_deg} items={vastu.items} />
            <table className="doc-table checks">
              <tbody>
                {vastu.items.map((i) => (
                  <tr key={i.room_id} className={i.score >= 75 ? "pass" : i.score <= 25 ? "fail" : "na"}
                    onClick={() => { const lv = b.levels.find((l) => l.name === i.level); if (lv) setLevel(lv.id); setView("plan"); select(i.room_id); }}
                    style={{ cursor: "pointer" }}>
                    <td className="st">{i.score >= 75 ? "✓" : i.score <= 25 ? "✕" : "~"}</td>
                    <td>
                      {i.name}
                      {b.levels.length > 1 && <span className="code">{i.level}</span>}
                      {i.tip && <div className="faint small">{i.tip}</div>}
                    </td>
                    <td className="faint">{i.zone_name}</td>
                    <td className="num">{i.score}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}

/** Eight-direction wheel with each room's zone. */
function Compass({ north, items }: { north: number; items: { zone: string; name: string; score: number }[] }) {
  const R = 78;
  const at = (deg: number, r: number) => {
    // screen angle: north up, compass bearing clockwise
    const a = ((deg - 90) * Math.PI) / 180;
    return [100 + r * Math.cos(a), 100 + r * Math.sin(a)];
  };
  const byZone = new Map<string, string[]>();
  for (const i of items) byZone.set(i.zone, [...(byZone.get(i.zone) ?? []), i.name]);
  return (
    <svg viewBox="0 0 200 200" className="compass" role="img" aria-label="Rooms by direction">
      <circle cx={100} cy={100} r={R + 14} fill="none" stroke="var(--line)" />
      {DIRS.map((d, k) => {
        const [x, y] = at(k * 45, R + 6);
        const [x2, y2] = at(k * 45 + 22.5, R + 14);
        return (
          <g key={d}>
            <line x1={100} y1={100} x2={x2} y2={y2} stroke="var(--line)" />
            <text x={x} y={y + 3} textAnchor="middle" fontSize={9} fontWeight={600} fill="var(--ink-2)">{d}</text>
            {(byZone.get(d) ?? []).slice(0, 3).map((n, j) => {
              const [tx, ty] = at(k * 45, R - 26 - j * 11);
              return <text key={j} x={tx} y={ty} textAnchor="middle" fontSize={7} fill="var(--ink)">{n.slice(0, 12)}</text>;
            })}
          </g>
        );
      })}
      {byZone.get("C") && <text x={100} y={103} textAnchor="middle" fontSize={7}>{byZone.get("C")![0].slice(0, 12)}</text>}
      <text x={100} y={196} textAnchor="middle" fontSize={7} fill="var(--ink-3)">plan up = {Math.round(north)}° from north</text>
    </svg>
  );
}
