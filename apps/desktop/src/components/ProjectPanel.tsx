// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { sortedLevels } from "../lib/geom";
import { useStore } from "../lib/store";
import type { Building, Side, Version } from "../lib/types";
import { Icon } from "./Icon";

/** Floors, plot, sheet details, versions and options. */
export function ProjectPanel({ b }: { b: Building }) {
  return (
    <>
      <Floors b={b} />
      <Plot b={b} />
      <Versions b={b} />
      <Sheets b={b} />
    </>
  );
}

function Floors({ b }: { b: Building }) {
  const { run, level, setLevel } = useStore();
  const [copy, setCopy] = useState<"outline" | "all" | "none">("outline");
  const lv = sortedLevels(b);
  const storey = (id: string) => {
    const hs = b.walls.filter((w) => w.level === id).map((w) => w.height);
    return hs.length ? Math.min(...hs) : b.settings.wall_height;
  };
  return (
    <section className="pp">
      <div className="panel-head"><h3><Icon name="layers" size={15} /> Floors</h3></div>
      {[...lv].reverse().map((l) => (
        <div key={l.id} className={`floor-row ${level === l.id ? "on" : ""}`}>
          <input className="fname" defaultValue={l.name} key={l.name} aria-label="Floor name" onFocus={() => setLevel(l.id)}
            onBlur={(e) => e.target.value.trim() && e.target.value !== l.name && void run("update_level", { id: l.id, name: e.target.value })} />
          <label title="Floor level above ground floor, mm">
            +<input defaultValue={l.elevation} key={`e${l.elevation}`} inputMode="numeric" aria-label="Floor level, mm"
              onBlur={(e) => Number(e.target.value) !== l.elevation && void run("update_level", { id: l.id, elevation: Number(e.target.value) })} />
          </label>
          <label title="Wall height on this floor, mm">
            h <input defaultValue={storey(l.id)} key={`h${storey(l.id)}`} inputMode="numeric" aria-label="Wall height, mm"
              onBlur={(e) => Number(e.target.value) !== storey(l.id) && void run("update_level", { id: l.id, height: Number(e.target.value) })} />
          </label>
          <button className="icon-btn" aria-label={`Delete ${l.name}`} title="Delete this floor and everything on it"
            disabled={lv.length === 1}
            onClick={() => window.confirm(`Delete ${l.name} and all its walls, rooms and furniture? (Undo brings it back.)`) &&
              void run("delete_level", { id: l.id })}>
            <Icon name="trash" size={14} />
          </button>
        </div>
      ))}
      <div className="row-actions">
        <select value={copy} onChange={(e) => setCopy(e.target.value as typeof copy)} aria-label="What to copy to the new floor">
          <option value="outline">Copy outer walls and windows</option>
          <option value="all">Copy every wall and opening</option>
          <option value="none">Start empty</option>
        </select>
        <button className="btn sm" onClick={() => void run("add_level", { copy, copy_from: level }, "Adding a floor…").then((ok) => {
          if (ok) {
            const all = sortedLevels(useStore.getState().building!);
            setLevel(all[all.length - 1].id);
          }
        })}>
          <Icon name="plus" size={13} /> Add floor
        </button>
      </div>
      <p className="faint small">New floors go on top and copy from the floor you're on. Stairs on a floor rise to the floor above.</p>
    </section>
  );
}

function outerBounds(b: Building) {
  const walls = b.walls.filter((w) => w.level === sortedLevels(b)[0].id);
  if (!walls.length) return null;
  const t = Math.max(...walls.map((w) => w.thickness)) / 2;
  const xs = walls.flatMap((w) => [w.start[0], w.end[0]]);
  const ys = walls.flatMap((w) => [w.start[1], w.end[1]]);
  return { x0: Math.min(...xs) - t, y0: Math.min(...ys) - t, x1: Math.max(...xs) + t, y1: Math.max(...ys) + t };
}

function Plot({ b }: { b: Building }) {
  const { run } = useStore();
  const s = b.site;
  const ob = outerBounds(b);
  const [w, setW] = useState("");
  const [d, setD] = useState("");
  useEffect(() => {
    setW(s ? String(s.width / 1000) : "");
    setD(s ? String(s.depth / 1000) : "");
  }, [s]);
  const sides: Side[] = ["bottom", "top", "left", "right"];
  const sideName = { bottom: "Bottom", top: "Top", left: "Left", right: "Right" };
  const gapL = s && ob ? (ob.x0 - s.origin[0]) / 1000 : null;
  const gapB = s && ob ? (ob.y0 - s.origin[1]) / 1000 : null;
  const setGap = (axis: 0 | 1, m: number) => {
    if (!s || !ob || !Number.isFinite(m)) return;
    const origin: [number, number] = axis === 0 ? [ob.x0 - m * 1000, s.origin[1]] : [s.origin[0], ob.y0 - m * 1000];
    void run("set_site", { origin });
  };
  return (
    <section className="pp">
      <div className="panel-head">
        <h3>Plot</h3>
        {s && <button className="btn sm ghost" onClick={() => void run("set_site", { clear: true })}>Remove</button>}
      </div>
      <div className="grid2">
        <label className="field"><span>Width (m, left–right)</span>
          <input value={w} inputMode="decimal" onChange={(e) => setW(e.target.value)} placeholder="e.g. 9.14" /></label>
        <label className="field"><span>Depth (m, bottom–top)</span>
          <input value={d} inputMode="decimal" onChange={(e) => setD(e.target.value)} placeholder="e.g. 15.24" /></label>
      </div>
      {(!s || Number(w) * 1000 !== s.width || Number(d) * 1000 !== s.depth) && (
        <button className="btn sm" disabled={!(Number(w) > 3 && Number(d) > 3)}
          onClick={() => void run("set_site", { width: Number(w) * 1000, depth: Number(d) * 1000 })}>
          {s ? "Update plot size" : "Set plot"} (building centred)
        </button>
      )}
      {s && (
        <>
          <div className="grid2">
            <label className="field"><span>Building from left edge (m)</span>
              <input defaultValue={gapL?.toFixed(2)} key={`l${gapL}`} inputMode="decimal" onBlur={(e) => setGap(0, Number(e.target.value))} /></label>
            <label className="field"><span>Building from bottom edge (m)</span>
              <input defaultValue={gapB?.toFixed(2)} key={`b${gapB}`} inputMode="decimal" onBlur={(e) => setGap(1, Number(e.target.value))} /></label>
          </div>
          <div className="field"><span>Road on</span>
            <div className="chips">
              {sides.map((sd) => (
                <button key={sd} className={`chip ${s.road_sides.includes(sd) ? "on" : ""}`} aria-pressed={s.road_sides.includes(sd)}
                  onClick={() => {
                    const next = s.road_sides.includes(sd) ? s.road_sides.filter((x) => x !== sd) : [...s.road_sides, sd];
                    if (next.length) void run("set_site", { road_sides: next });
                  }}>
                  {sideName[sd]}
                </button>
              ))}
            </div>
          </div>
          <div className="grid2">
            <label className="field"><span>Road width (m)</span>
              <input defaultValue={s.road_width / 1000} key={`r${s.road_width}`} inputMode="decimal"
                onBlur={(e) => Number(e.target.value) * 1000 !== s.road_width && void run("set_site", { road_width: Number(e.target.value) * 1000 })} /></label>
            <label className="field"><span>North (° plan-up from north)</span>
              <input defaultValue={s.north_deg} key={`n${s.north_deg}`} inputMode="decimal"
                onBlur={(e) => Number(e.target.value) !== s.north_deg && void run("set_site", { north_deg: Number(e.target.value) })} /></label>
          </div>
          <p className="faint small">North 0 = the top of the plan faces north; 90 = it faces east. Used by Vastu and the north arrow.</p>
        </>
      )}
    </section>
  );
}

function Versions({ b }: { b: Building }) {
  const { notify, replace, setCompare, setView, openProject, projects, loadProjects } = useStore();
  const [list, setList] = useState<Version[]>([]);
  const [name, setName] = useState("");
  const load = () => api.versions(b.id).then(setList, () => undefined);
  useEffect(() => {
    void load();
    void loadProjects();
  }, [b.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const err = (e: unknown) => notify(e instanceof Error ? e.message : String(e), "error");
  const compare = async (label: string, q: { version?: number; other?: string }) => {
    try {
      setCompare({ label, diff: await api.compare(b.id, q) });
      setView("plan");
    } catch (e) {
      err(e);
    }
  };
  const options = projects.filter((p) => p.branch_of?.parent_id === b.id);
  return (
    <section className="pp">
      <div className="panel-head"><h3><Icon name="branch" size={15} /> Versions and options</h3></div>
      {b.branch_of && (
        <div className="option-banner">
          <div>
            <b>Option “{b.branch_of.option}”</b> of {b.branch_of.parent_name}
          </div>
          <div className="row-actions">
            <button className="btn sm" onClick={() => void compare(b.branch_of!.parent_name, { other: b.branch_of!.parent_id })}>
              <Icon name="compare" size={13} /> Compare with main
            </button>
            <button className="btn sm dark" onClick={async () => {
              if (!window.confirm(`Make ${b.branch_of!.parent_name} match this option? (You can undo it there.)`)) return;
              try {
                const main = await api.adopt(b.id);
                notify(`${main.name} now uses this option.`, "info", { label: "Open", run: () => void openProject(main.id) });
              } catch (e) {
                err(e);
              }
            }}>Use this option</button>
          </div>
        </div>
      )}
      <div className="row-actions">
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Name this version, e.g. Client v2" aria-label="Version name"
          onKeyDown={(e) => e.key === "Enter" && name.trim() && (e.currentTarget.nextElementSibling as HTMLButtonElement)?.click()} />
        <button className="btn sm" disabled={!name.trim()} onClick={async () => {
          try {
            await api.saveVersion(b.id, name);
            setName("");
            await load();
            notify("Version saved.");
          } catch (e) {
            err(e);
          }
        }}>Save</button>
      </div>
      {list.map((v) => (
        <div key={v.id} className="version-row">
          <div>
            <b>{v.name}</b>
            <span className="faint small">
              {new Date(v.ts).toLocaleDateString(undefined, { day: "numeric", month: "short" })} · {v.area_m2} m² · {v.floors} floor{v.floors > 1 ? "s" : ""}
            </span>
          </div>
          <div className="row-actions">
            <button className="btn sm ghost" title="Show what changed since this version" onClick={() => void compare(`“${v.name}”`, { version: v.id })}>Compare</button>
            <button className="btn sm ghost" title="Go back to this version (undoable)" onClick={async () => {
              try {
                await replace(await api.restoreVersion(b.id, v.id));
                notify(`Back to “${v.name}”. Undo to return.`);
              } catch (e) {
                err(e);
              }
            }}>Restore</button>
            <button className="btn sm ghost" title="Try a change from this version without touching the main design" onClick={async () => {
              const n = window.prompt("Name for this option", "Option A");
              if (!n) return;
              try {
                const o = await api.makeOption(b.id, n, v.id);
                await loadProjects();
                notify(`Option “${n}” created.`, "info", { label: "Open", run: () => void openProject(o.id) });
              } catch (e) {
                err(e);
              }
            }}>Option</button>
            <button className="icon-btn" aria-label={`Delete version ${v.name}`} onClick={async () => {
              await api.deleteVersion(b.id, v.id).catch(err);
              await load();
            }}><Icon name="trash" size={13} /></button>
          </div>
        </div>
      ))}
      {!list.length && <p className="faint small">Save a named version before showing the client, then compare or go back any time.</p>}
      {!b.branch_of && (
        <button className="btn sm" onClick={async () => {
          const n = window.prompt("Name for this option (a copy you can change freely)", "Option A");
          if (!n) return;
          try {
            const o = await api.makeOption(b.id, n);
            await loadProjects();
            notify(`Option “${n}” created.`, "info", { label: "Open", run: () => void openProject(o.id) });
          } catch (e) {
            err(e);
          }
        }}><Icon name="branch" size={13} /> Try an option</button>
      )}
      {options.length > 0 && (
        <div className="options-list">
          <span className="label">Options of this design</span>
          {options.map((o) => (
            <div key={o.id} className="version-row">
              <div><b>{o.branch_of?.option}</b><span className="faint small">{o.area_m2} m²</span></div>
              <div className="row-actions">
                <button className="btn sm ghost" onClick={() => void compare(`option “${o.branch_of?.option}”`, { other: o.id })}>Compare</button>
                <button className="btn sm ghost" onClick={() => void openProject(o.id)}>Open</button>
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function Sheets({ b }: { b: Building }) {
  const { run, saveFile, notify } = useStore();
  const [eng, setEng] = useState<Record<string, string> | null>(null);
  useEffect(() => {
    api.engineer().then(setEng, () => undefined);
  }, []);
  const tb = b.title_block;
  const field = (k: "client" | "site_address" | "job_no", label: string) => (
    <label className="field"><span>{label}</span>
      <input defaultValue={tb[k]} key={`${k}${tb[k]}`} onBlur={(e) => e.target.value !== tb[k] && void run("set_title_block", { [k]: e.target.value })} /></label>
  );
  return (
    <section className="pp">
      <div className="panel-head"><h3><Icon name="sheet" size={15} /> Drawing sheets</h3></div>
      {field("client", "Client")}
      {field("site_address", "Site address")}
      {field("job_no", "Job no.")}
      {eng && (
        <details>
          <summary>Your details on every sheet</summary>
          {(["firm", "engineer", "licence", "contact"] as const).map((k) => (
            <label key={k} className="field"><span>{{ firm: "Firm", engineer: "Engineer", licence: "Registration / licence no.", contact: "Phone / email" }[k]}</span>
              <input defaultValue={eng[k]} onBlur={async (e) => {
                if (e.target.value === eng[k]) return;
                try {
                  setEng(await api.setEngineer({ ...eng, [k]: e.target.value }));
                } catch (err) {
                  notify(String(err), "error");
                }
              }} /></label>
          ))}
          <p className="faint small">Saved on this computer only, for all projects.</p>
        </details>
      )}
      <button className="btn sm dark" onClick={() => void saveFile("pdf")}><Icon name="download" size={13} /> Make drawing set (PDF)</button>
      <p className="faint small">A3: a plan per floor, elevations, and schedules with the estimate summary.</p>
    </section>
  );
}
