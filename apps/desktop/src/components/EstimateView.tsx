// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { useStore } from "../lib/store";
import type { Estimate } from "../lib/types";
import { Icon } from "./Icon";

const inr = (n: number) => n.toLocaleString("en-IN", { maximumFractionDigits: 0 });
const qty = (n: number, unit: string) => (unit === "kg" ? n.toLocaleString("en-IN", { maximumFractionDigits: 0 }) : n.toFixed(2));

/** Quantity takeoff + cost estimate from the model. Rates are editable per item. */
export default function EstimateView() {
  const { building, run, saveFile, notify, replace } = useStore();
  const b = building!;
  const [est, setEst] = useState<Estimate | null>(null);
  const [packs, setPacks] = useState<{ id: string; name: string; note: string }[]>([]);
  const [perFloor, setPerFloor] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let live = true;
    api.estimate(b.id).then((e) => live && setEst(e), (e) => notify(String(e.message ?? e), "error"));
    return () => {
      live = false;
    };
  }, [b.id, b.revision, notify]);
  useEffect(() => {
    api.ratePacks().then((r) => setPacks(r.packs), () => undefined);
  }, []);

  if (!est) return <div className="loading3d">Measuring the building…</div>;
  if (!est.rows.length)
    return (
      <div className="doc-view">
        <div className="empty">Draw walls that close into rooms, and the quantities appear here.</div>
      </div>
    );

  const setRate = (code: string, v: string) => {
    const n = v.trim() === "" ? null : Number(v.replace(/,/g, ""));
    if (n !== null && (!Number.isFinite(n) || n < 0)) return;
    void run("set_estimate", { rates: { [code]: n } });
  };

  return (
    <div className="doc-view">
      <header className="doc-head">
        <div>
          <h2>Estimate</h2>
          <p className="faint">
            Built-up {est.built_up_m2} m² · {est.levels.length} floor{est.levels.length > 1 ? "s" : ""} · measured from the model
          </p>
        </div>
        <div className="doc-total">
          <span className="faint">Estimated cost</span>
          <b>₹ {inr(est.total)}</b>
          {est.per_m2 && <span className="faint">₹ {inr(est.per_m2)} per m² built-up</span>}
        </div>
      </header>

      <div className="doc-bar">
        <label>
          Rates
          <select value={b.estimate.pack} onChange={(e) => void run("set_estimate", { pack: e.target.value })}>
            {packs.map((p) => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
          </select>
        </label>
        <button className="btn sm" onClick={() => fileRef.current?.click()} title="A CSV with lines of item code,rate">
          <Icon name="upload" size={14} /> Load my rates (CSV)
        </button>
        <input ref={fileRef} type="file" accept=".csv,text/csv" hidden onChange={async (e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (!f) return;
          try {
            const r = await api.uploadRates(b.id, f);
            await replace(r.building);
            notify(`${r.updated} rates loaded from ${f.name}.`);
          } catch (err) {
            notify(err instanceof Error ? err.message : String(err), "error");
          }
        }} />
        {est.levels.length > 1 && (
          <label className="check">
            <input type="checkbox" checked={perFloor} onChange={(e) => setPerFloor(e.target.checked)} /> Quantities per floor
          </label>
        )}
        <div className="spacer" />
        <button className="btn sm" onClick={() => void saveFile("xlsx")}><Icon name="download" size={14} /> Excel</button>
        <button className="btn sm ghost" onClick={() => void saveFile("csv")}>CSV</button>
        <button className="btn sm ghost" onClick={() => void saveFile("pdf")}><Icon name="sheet" size={14} /> Drawing set</button>
      </div>
      <p className="note">{est.pack_note}</p>

      <table className="doc-table">
        <thead>
          <tr>
            <th>Item</th>
            {perFloor && est.levels.map((l) => <th key={l.id} className="num">{l.name}</th>)}
            <th className="num">Quantity</th>
            <th>Unit</th>
            <th className="num">Rate (₹)</th>
            <th className="num">Amount (₹)</th>
          </tr>
        </thead>
        <tbody>
          {est.rows.map((r) => (
            <tr key={r.code}>
              <td>
                {r.description}
                <span className="code">{r.code}</span>
              </td>
              {perFloor && est.levels.map((l) => <td key={l.id} className="num">{qty(r.per_level[l.id] ?? 0, r.unit)}</td>)}
              <td className="num">{qty(r.qty, r.unit)}</td>
              <td>{r.unit}</td>
              <td className="num">
                <RateInput value={r.rate} yours={r.rate_source === "yours"} onCommit={(v) => setRate(r.code, v)} />
              </td>
              <td className="num">{inr(r.amount)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <td colSpan={(perFloor ? est.levels.length : 0) + 4}>Subtotal</td>
            <td className="num">{inr(est.subtotal)}</td>
          </tr>
          <tr>
            <td colSpan={(perFloor ? est.levels.length : 0) + 3}>Contingencies and sundries</td>
            <td className="num">
              <RateInput value={est.contingency_pct} suffix="%" yours={"contingency_pct" in b.estimate.overrides}
                onCommit={(v) => setRate("contingency_pct", v)} />
            </td>
            <td className="num">{inr(est.contingency)}</td>
          </tr>
          <tr className="total">
            <td colSpan={(perFloor ? est.levels.length : 0) + 4}>Total</td>
            <td className="num">₹ {inr(est.total)}</td>
          </tr>
        </tfoot>
      </table>
      <p className="note">{est.excluded} Rates you typed are highlighted; clear a rate to go back to the pack.</p>
    </div>
  );
}

function RateInput({ value, yours, onCommit, suffix }: { value: number; yours: boolean; onCommit: (v: string) => void; suffix?: string }) {
  const [v, setV] = useState(String(value));
  useEffect(() => setV(String(value)), [value]);
  return (
    <span className={`rate${yours ? " yours" : ""}`}>
      <input value={v} inputMode="decimal" aria-label="Rate" onChange={(e) => setV(e.target.value)}
        onBlur={() => v !== String(value) && onCommit(v)} onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} />
      {suffix}
    </span>
  );
}
