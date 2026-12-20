// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import { useEffect, useState } from "react";
import { dist, fmtMm, stairFlightWidth, stairGoing } from "../lib/geom";
import { findElement, useStore } from "../lib/store";
import { api } from "../lib/api";
import type { Building, Facade, Furniture, Issue, Opening, Room, Stair, Swatch, ValueStatus, Wall } from "../lib/types";
import { Icon } from "./Icon";
import { AssistantPanel } from "./AssistantPanel";
import { ProjectPanel } from "./ProjectPanel";

type Tab = "review" | "inspect" | "design" | "rooms" | "project" | "ai";

export function SidePanel() {
  const { building, selection } = useStore();
  const [tab, setTab] = useState<Tab>("review");
  useEffect(() => {
    if (selection) setTab("inspect");
  }, [selection]);
  if (!building) return null;
  const toCheck = building.issues.length;
  return (
    <aside className="side">
      <div className="side-tabs" role="tablist">
        <button role="tab" aria-selected={tab === "review"} className={tab === "review" ? "on" : ""} onClick={() => setTab("review")}>
          Review <span className={`count ${toCheck ? "warn" : ""}`}>{toCheck}</span>
        </button>
        <button role="tab" aria-selected={tab === "inspect"} className={tab === "inspect" ? "on" : ""} onClick={() => setTab("inspect")}>
          Inspect
        </button>
        <button role="tab" aria-selected={tab === "design"} className={tab === "design" ? "on" : ""} onClick={() => setTab("design")}>
          Design
        </button>
        <button role="tab" aria-selected={tab === "rooms"} className={tab === "rooms" ? "on" : ""} onClick={() => setTab("rooms")}>
          Rooms <span className="count">{building.rooms.length}</span>
        </button>
        <button role="tab" aria-selected={tab === "project"} className={tab === "project" ? "on" : ""} onClick={() => setTab("project")}>
          Project
        </button>
        <button role="tab" aria-selected={tab === "ai"} className={tab === "ai" ? "on" : ""} onClick={() => setTab("ai")}
          title="Design assistant">
          <Icon name="sparkle" size={13} /> AI
        </button>
      </div>
      <div className="side-body">
        {tab === "review" && <Review b={building} />}
        {tab === "inspect" && <Inspect b={building} />}
        {tab === "design" && <Design b={building} />}
        {tab === "rooms" && <Rooms b={building} />}
        {tab === "project" && <ProjectPanel b={building} />}
        {tab === "ai" && <AssistantPanel b={building} />}
      </div>
    </aside>
  );
}

// ---------------------------------------------------------------- review

function Review({ b }: { b: Building }) {
  const area = b.rooms.reduce((s, r) => s + r.area_m2, 0);
  const order = { error: 0, warning: 1, info: 2 };
  const issues = [...b.issues].sort((x, y) => order[x.severity] - order[y.severity]);
  return (
    <>
      <div className="summary">
        <div>
          <b>{area.toFixed(1)}</b>
          <span className="faint">m² carpet</span>
        </div>
        <div>
          <b>{b.rooms.length}</b>
          <span className="faint">rooms</span>
        </div>
        <div>
          <b>{b.openings.length}</b>
          <span className="faint">openings</span>
        </div>
      </div>
      <div className="faint" style={{ fontSize: 12.5 }}>
        <span className="mono">{b.source.filename ?? "Drawn here"}</span>
        {b.source.kind && b.source.kind !== "empty" && (
          <>
            {" · units "}
            {b.source.units} <Status s={b.source.units_status} />
          </>
        )}
      </div>
      {b.source.reader && (
        <div className="faint mono" style={{ fontSize: 11, lineHeight: 1.45 }} title="How this drawing was read">
          {b.source.reader}
        </div>
      )}
      {issues.length === 0 ? (
        <div className="allgood">
          <div className="big">✓</div>
          <p>Nothing to check. Every value is measured or confirmed.</p>
        </div>
      ) : (
        issues.map((i) => <IssueCard key={i.id} i={i} b={b} />)
      )}
    </>
  );
}

function IssueCard({ i, b }: { i: Issue; b: Building }) {
  const { run, select, setTool, setView } = useStore();
  const [h, setH] = useState(String(b.settings.wall_height));
  const show = i.element_ids.length > 0 && (
    <button className="btn sm ghost" onClick={() => { setView("plan"); select(i.element_ids[0]); }}>
      Show
    </button>
  );
  let actions: React.ReactNode = show;
  if (i.code === "height_assumed") {
    actions = (
      <form className="field" onSubmit={(e) => { e.preventDefault(); void run("confirm_values", { field: "wall_height", value: Number(h) }); }}>
        <span className="row">
          <input aria-label="Wall height in mm" inputMode="numeric" value={h} onChange={(e) => setH(e.target.value)} />
          <span className="unit">mm</span>
          <button className="btn sm primary" type="submit" disabled={!(Number(h) >= 1000 && Number(h) <= 20000)}>
            <Icon name="check" size={14} /> Confirm
          </button>
        </span>
      </form>
    );
  } else if (i.code === "opening_heights_assumed") {
    actions = (
      <div className="actions">
        <button className="btn sm primary" onClick={() => void run("confirm_values", { field: "openings" })}>
          <Icon name="check" size={14} /> These are right
        </button>
        <button className="btn sm" onClick={() => { select(null); }} title="Edit the defaults in Inspect with nothing selected">
          Change defaults
        </button>
      </div>
    );
  } else if (i.code === "units_inferred" || i.code === "scale_assumed") {
    actions = (
      <div className="actions">
        <button className="btn sm primary" onClick={() => setTool("calibrate")}>Calibrate</button>
        {i.code === "units_inferred" && (
          <button className="btn sm" onClick={() => void run("confirm_values", { field: "units" })}>Units are right</button>
        )}
      </div>
    );
  } else if (i.code === "opening_unlabelled" && i.element_ids[0]) {
    const id = i.element_ids[0];
    actions = (
      <div className="actions">
        <button className="btn sm primary" onClick={() => void run("update_opening", { id, kind: "door" })}>Door</button>
        <button className="btn sm" onClick={() => void run("update_opening", { id, kind: "window" })}>Window</button>
        <button className="btn sm" onClick={() => void run("update_opening", { id, kind: "void" })}>Open doorway</button>
        {show}
      </div>
    );
  } else if (i.fix) {
    const fix = i.fix;
    actions = (
      <div className="actions">
        <button className="btn sm primary" onClick={() => void run(fix.op, fix.params)}>Fix</button>
        {show}
      </div>
    );
  }
  return (
    <div className={`issue ${i.severity}`}>
      <span className="sev" aria-label={i.severity} />
      <div style={{ minWidth: 0, flex: 1 }}>
        <p>{i.message}</p>
        {actions && <div className="actions">{actions}</div>}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- inspect

function Status({ s }: { s: ValueStatus | undefined }) {
  if (!s) return null;
  const text = { measured: "from drawing", inferred: "assumed", confirmed: "confirmed", user: "edited" }[s];
  return <span className={`status ${s}`}>{text}</span>;
}

function NumField({ label, value, status, onCommit, min, max }: {
  label: string; value: number; status?: ValueStatus; onCommit: (v: number) => void; min: number; max: number;
}) {
  const [v, setV] = useState(String(Math.round(value)));
  useEffect(() => setV(String(Math.round(value))), [value]);
  const n = Number(v);
  const valid = v.trim() !== "" && Number.isFinite(n) && n >= min && n <= max;
  const commit = () => {
    if (valid && Math.round(n) !== Math.round(value)) onCommit(n);
    else if (!valid) setV(String(Math.round(value)));
  };
  return (
    <label className="field">
      <span className="panel-head">
        <span className="label">{label}</span>
        <Status s={status} />
      </span>
      <span className="row">
        <input inputMode="numeric" value={v} onChange={(e) => setV(e.target.value)} onBlur={commit}
          onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} aria-invalid={!valid} />
        <span className="unit">mm</span>
      </span>
      {!valid && <span style={{ color: "var(--err)", fontSize: 12 }}>Enter {min}–{max} mm</span>}
    </label>
  );
}

function Inspect({ b }: { b: Building }) {
  const { selection } = useStore();
  const found = findElement(b, selection);
  if (!found) return <ProjectSettings b={b} />;
  if (found.type === "wall") return <WallProps w={found.el} b={b} />;
  if (found.type === "opening") return <OpeningProps o={found.el} b={b} />;
  if (found.type === "furniture") return <FurnitureProps f={found.el} />;
  if (found.type === "stair") return <StairProps st={found.el} />;
  return <RoomProps r={found.el} b={b} />;
}

function WallProps({ w, b }: { w: Wall; b: Building }) {
  const { run } = useStore();
  const n = b.openings.filter((o) => o.wall_id === w.id).length;
  return (
    <>
      <div className="panel-head">
        <h3>Wall <span className="faint mono" style={{ fontSize: 13 }}>{w.id}</span></h3>
        <span className="mono muted">{fmtMm(dist(w.start, w.end))}</span>
      </div>
      <div className="grid2">
        <NumField label="Thickness" value={w.thickness} status={w.status.thickness} min={50} max={1000}
          onCommit={(v) => void run("update_wall", { id: w.id, thickness: v })} />
        <NumField label="Height" value={w.height} status={w.status.height} min={500} max={20000}
          onCommit={(v) => void run("update_wall", { id: w.id, height: v })} />
      </div>
      <p className="faint" style={{ margin: 0, fontSize: 12.5 }}>
        Drag the wall to slide it (joined walls stretch with it). Drag its round handles to move an end. {n} opening{n === 1 ? "" : "s"}.
      </p>
      <Provenance conf={w.confidence} source={w.provenance.source} layer={w.provenance.layer} handles={w.provenance.handles} />
      <button className="btn sm danger" onClick={() => void run("delete_element", { id: w.id })}>
        <Icon name="trash" size={14} /> Delete wall
      </button>
    </>
  );
}

function OpeningProps({ o, b }: { o: Opening; b: Building }) {
  const { run } = useStore();
  const w = b.walls.find((x) => x.id === o.wall_id);
  return (
    <>
      <div className="panel-head">
        <h3>{o.kind === "door" ? "Door" : o.kind === "window" ? "Window" : "Opening"} <span className="faint mono" style={{ fontSize: 13 }}>{o.id}</span></h3>
      </div>
      <label className="field">
        <span className="label">Type</span>
        <select value={o.kind} onChange={(e) => void run("update_opening", { id: o.id, kind: e.target.value })}>
          <option value="door">Door</option>
          <option value="window">Window</option>
          <option value="void">Open doorway (no door)</option>
        </select>
      </label>
      <div className="grid2">
        <NumField label="Width" value={o.width} status={o.status.width} min={300} max={6000}
          onCommit={(v) => void run("update_opening", { id: o.id, width: v })} />
        <NumField label="Height" value={o.height} status={o.status.height} min={300} max={10000}
          onCommit={(v) => void run("update_opening", { id: o.id, height: v })} />
        {o.kind === "window" && (
          <NumField label="Sill" value={o.sill} status={o.status.sill} min={0} max={5000}
            onCommit={(v) => void run("update_opening", { id: o.id, sill: v })} />
        )}
        <NumField label="From wall start" value={o.offset} min={0} max={w ? dist(w.start, w.end) : 100000}
          onCommit={(v) => void run("update_opening", { id: o.id, offset: v })} />
      </div>
      {o.kind === "door" && (
        <div className="field">
          <span className="panel-head">
            <span className="label">Swing</span>
            <Status s={o.status.swing} />
          </span>
          <div style={{ display: "flex", gap: 6 }}>
            <button className="btn sm" onClick={() => void run("update_opening", { id: o.id, swing: o.swing === "left" ? "right" : "left" })}>
              Open to other side
            </button>
            <button className="btn sm" onClick={() => void run("update_opening", { id: o.id, hinge: o.hinge === "start" ? "end" : "start" })}>
              Hinge on other jamb
            </button>
          </div>
        </div>
      )}
      <p className="faint" style={{ margin: 0, fontSize: 12.5 }}>Drag it along the wall in the plan to move it.</p>
      <Provenance conf={o.confidence} source={o.provenance.source} layer={o.provenance.layer} handles={o.provenance.handles} />
      <button className="btn sm danger" onClick={() => void run("delete_element", { id: o.id })}>
        <Icon name="trash" size={14} /> Delete
      </button>
    </>
  );
}

function RoomProps({ r, b }: { r: Room; b: Building }) {
  const { run, catalogue } = useStore();
  const fin = b.finishes.rooms[r.id];
  const items = b.furniture.filter((f) => f.room_id === r.id);
  const [name, setName] = useState(r.name);
  useEffect(() => setName(r.name), [r.name]);
  return (
    <>
      <div className="panel-head">
        <h3>Room</h3>
        <span className="mono muted">{r.area_m2.toFixed(2)} m²</span>
      </div>
      <label className="field">
        <span className="panel-head">
          <span className="label">Name</span>
          <Status s={r.name_status} />
        </span>
        <input value={name} maxLength={60} onChange={(e) => setName(e.target.value)}
          onBlur={() => name.trim() && name !== r.name && void run("rename_room", { id: r.id, name })}
          onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} />
      </label>
      <p className="faint" style={{ margin: 0, fontSize: 12.5 }}>
        Rooms come from closed wall loops. Area is carpet area (inside the walls). Move walls to resize the room.
      </p>
      {catalogue && (
        <>
          <SwatchPick label="Floor" options={catalogue.floors} value={fin?.floor ?? null}
            onPick={(v) => void run("set_room_finish", { room_id: r.id, floor: v })} />
          <SwatchPick label="Walls" options={catalogue.paints} value={fin?.walls ?? null}
            onPick={(v) => void run("set_room_finish", { room_id: r.id, walls: v })} />
        </>
      )}
      <div className="panel-head" style={{ borderTop: "1px solid var(--line)", paddingTop: 10 }}>
        <span className="label">Furniture · {items.length}</span>
        <button className="btn sm" onClick={() => void run("auto_furnish", { room_ids: [r.id] }, `Furnishing ${r.name}…`)}>
          <Icon name="sparkle" size={14} /> {items.length ? "Refurnish" : "Furnish"}
        </button>
      </div>
      <AddItem room={r} />
    </>
  );
}

function SwatchPick({ label, options, value, onPick }: { label: string; options: Swatch[]; value: string | null; onPick: (v: string | null) => void }) {
  const rgb = (c: [number, number, number]) => `rgb(${c.map((x) => Math.round(x * 255)).join(",")})`;
  return (
    <div className="field">
      <span className="panel-head">
        <span className="label">{label}</span>
        <span className="faint" style={{ fontSize: 12 }}>{value ? options.find((o) => o.id === value)?.name : "From the style"}</span>
      </span>
      <div className="swatches">
        <button className={`sw auto ${value === null ? "on" : ""}`} title="From the style" onClick={() => onPick(null)}>A</button>
        {options.map((o) => (
          <button key={o.id} className={`sw ${value === o.id ? "on" : ""}`} title={o.name} aria-label={o.name}
            style={{ background: rgb(o.rgb) }} onClick={() => onPick(o.id)} />
        ))}
      </div>
    </div>
  );
}

function AddItem({ room }: { room: Room }) {
  const { run, catalogue } = useStore();
  const [pick, setPick] = useState("");
  if (!catalogue) return null;
  return (
    <div style={{ display: "flex", gap: 6 }}>
      <select value={pick} onChange={(e) => setPick(e.target.value)} aria-label="Add an item" style={{ flex: 1 }}>
        <option value="">Add an item…</option>
        {catalogue.assets.map((a) => (
          <option key={a.id} value={a.id}>{a.name}</option>
        ))}
      </select>
      <button className="btn sm" disabled={!pick}
        onClick={() => void run("add_furniture", { asset: pick, room_id: room.id }).then((ok) => ok && setPick(""))}>
        Add
      </button>
    </div>
  );
}

function FurnitureProps({ f }: { f: Furniture }) {
  const { run, catalogue } = useStore();
  const a = catalogue?.assets.find((x) => x.id === f.asset);
  return (
    <>
      <div className="panel-head">
        <h3>{a?.name ?? f.asset} <span className="faint mono" style={{ fontSize: 13 }}>{f.id}</span></h3>
      </div>
      <div className="mono muted" style={{ fontSize: 12.5 }}>
        {fmtMm(f.size[0])} × {fmtMm(f.size[1])} · {fmtMm(f.size[2])} high
      </div>
      <div style={{ display: "flex", gap: 6 }}>
        <button className="btn sm" onClick={() => void run("update_furniture", { id: f.id, rotation: (f.rotation + 270) % 360 })}>⟲ 90°</button>
        <button className="btn sm" onClick={() => void run("update_furniture", { id: f.id, rotation: (f.rotation + 90) % 360 })}>⟳ 90°</button>
      </div>
      {a?.resizable && (
        <NumField label="Width" value={f.size[0]} min={200} max={6000}
          onCommit={(v) => void run("update_furniture", { id: f.id, width: v })} />
      )}
      <p className="faint" style={{ margin: 0, fontSize: 12.5 }}>
        Drag it in the plan to move it. <span className="kbd">R</span> rotates it. Items you move or change are kept when you refurnish.
      </p>
      <div className="prov">
        {f.status === "inferred" ? "PLACED BY AUTO-FURNISH" : f.status === "measured" ? "READ FROM THE DRAWING" : "PLACED BY YOU"}
        {f.provenance.note ? ` · ${f.provenance.note}` : ""}
        {a ? ` · ${a.licence}` : ""}
      </div>
      <button className="btn sm danger" onClick={() => void run("delete_element", { id: f.id })}>
        <Icon name="trash" size={14} /> Remove
      </button>
    </>
  );
}

function StairProps({ st }: { st: Stair }) {
  const { run } = useStore();
  return (
    <>
      <div className="panel-head">
        <h3>Stair <span className="faint mono" style={{ fontSize: 13 }}>{st.id}</span></h3>
        <span className="mono muted">{st.treads} treads</span>
      </div>
      <div className="mono muted" style={{ fontSize: 12.5 }}>
        {fmtMm(st.width)} × {fmtMm(st.length)} · going {Math.round(stairGoing(st))} mm
        {st.kind === "dogleg" && <> · flights {fmtMm(stairFlightWidth(st))} wide</>}
      </div>
      <div className="seg" role="radiogroup" aria-label="Stair type">
        {(["straight", "dogleg"] as const).map((kd) => (
          <button key={kd} role="radio" aria-checked={st.kind === kd} className={st.kind === kd ? "on" : ""}
            onClick={() => st.kind !== kd && void run("update_stair", { id: st.id, kind: kd })}>
            {kd === "straight" ? "Straight" : "Dog-leg (half landing)"}
          </button>
        ))}
      </div>
      <div className="field">
        <span className="panel-head">
          <span className="label">Way up</span>
          <Status s={st.status.direction} />
        </span>
        <button className="btn sm" onClick={() => void run("update_stair", { id: st.id, flip: true })}>Up is the other way</button>
      </div>
      <div className="grid2">
        <NumField label={st.kind === "dogleg" ? "Overall width" : "Width"} value={st.width} min={600} max={4000} onCommit={(v) => void run("update_stair", { id: st.id, width: v })} />
        <label className="field">
          <span className="label">Treads</span>
          <input type="number" min={3} max={40} defaultValue={st.treads}
            onBlur={(e) => Number(e.target.value) !== st.treads && void run("update_stair", { id: st.id, treads: Number(e.target.value) })} />
        </label>
      </div>
      <div className="prov">{st.provenance.source.toUpperCase()}{st.provenance.note ? ` · ${st.provenance.note}` : ""}</div>
      <button className="btn sm danger" onClick={() => void run("delete_element", { id: st.id })}>
        <Icon name="trash" size={14} /> Remove stair
      </button>
    </>
  );
}

// ---------------------------------------------------------------- design

function Design({ b }: { b: Building }) {
  const { run, catalogue } = useStore();
  if (!catalogue) return <p className="muted">Loading the asset library…</p>;
  const auto = b.furniture.filter((f) => f.status === "inferred").length;
  return (
    <>
      <div className="panel-head">
        <h3>Furniture</h3>
        <span className="mono muted">{b.furniture.length} items</span>
      </div>
      <p className="faint" style={{ margin: 0, fontSize: 12.5 }}>
        Places furniture by room type, clear of doors, door swings and windows. Anything you moved or added yourself is kept.
      </p>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
        <button className="btn primary sm" disabled={!b.rooms.length}
          onClick={() => void run("auto_furnish", {}, "Furnishing every room…")}>
          <Icon name="sparkle" size={14} /> {b.furniture.length ? "Refurnish all rooms" : "Furnish all rooms"}
        </button>
        {b.furniture.length > 0 && (
          <button className="btn sm" onClick={() => void run("clear_furniture", {})}>Clear all</button>
        )}
      </div>
      {auto > 0 && <div className="faint" style={{ fontSize: 12 }}>{auto} placed automatically (dashed in the plan).</div>}

      <div className="panel-head" style={{ borderTop: "1px solid var(--line)", paddingTop: 12 }}>
        <h3>Style</h3>
      </div>
      <div className="style-grid">
        {catalogue.styles.map((st) => (
          <button key={st.id} className={`style-card ${b.finishes.style === st.id ? "on" : ""}`}
            onClick={() => b.finishes.style !== st.id && void run("set_style", { style: st.id })}>
            <b>{st.name}</b>
            <span>{st.blurb}</span>
          </button>
        ))}
      </div>

      <FacadePicker b={b} />

      <div className="panel-head" style={{ borderTop: "1px solid var(--line)", paddingTop: 12 }}>
        <h3>Lighting</h3>
      </div>
      <div className="seg" role="radiogroup" aria-label="Lighting">
        {catalogue.lighting.map((l) => (
          <button key={l.id} role="radio" aria-checked={b.finishes.lighting === l.id} className={b.finishes.lighting === l.id ? "on" : ""}
            onClick={() => void run("set_lighting", { lighting: l.id })}>
            {l.name}
          </button>
        ))}
      </div>
      <p className="faint" style={{ margin: 0, fontSize: 12.5 }}>
        Used by the 3D view, walkthrough and renders. Select a room to change its floor or wall colour.
      </p>

      <div className="panel-head" style={{ borderTop: "1px solid var(--line)", paddingTop: 12 }}>
        <h3>Asset library</h3>
      </div>
      <p className="faint" style={{ margin: 0, fontSize: 12.5 }}>
        {catalogue.assets.length} items in the CivilPlan core pack (CC0, made for this app). To use your own model for an
        item, put a GLB named after it (for example <span className="mono">sofa_3.glb</span>) in:
      </p>
      <div className="mono" style={{ fontSize: 11.5, wordBreak: "break-all" }}>{catalogue.asset_folder}</div>
      {catalogue.asset_overrides.length > 0 && (
        <div className="faint" style={{ fontSize: 12 }}>Using your models for: {catalogue.asset_overrides.join(", ")}</div>
      )}
    </>
  );
}

function ProjectSettings({ b }: { b: Building }) {
  const { run } = useStore();
  const s = b.settings;
  return (
    <>
      <div className="panel-head">
        <h3>Project defaults</h3>
      </div>
      <p className="faint" style={{ margin: 0, fontSize: 12.5 }}>
        Used where the drawing doesn't say. Changing a default updates every element still using it. Select a wall,
        opening or room to edit it.
      </p>
      <div className="grid2">
        <NumField label="Wall height" value={s.wall_height} min={1000} max={20000} onCommit={(v) => void run("update_settings", { wall_height: v })} />
        <NumField label="New wall thickness" value={s.default_wall_thickness} min={50} max={1000} onCommit={(v) => void run("update_settings", { default_wall_thickness: v })} />
        <NumField label="Door height" value={s.door_height} min={1500} max={4000} onCommit={(v) => void run("update_settings", { door_height: v })} />
        <NumField label="Window height" value={s.window_height} min={300} max={4000} onCommit={(v) => void run("update_settings", { window_height: v })} />
        <NumField label="Window sill" value={s.window_sill} min={0} max={3000} onCommit={(v) => void run("update_settings", { window_sill: v })} />
      </div>
    </>
  );
}

function Provenance({ conf, source, layer, handles }: { conf: number; source: string; layer: string | null; handles: string[] }) {
  return (
    <div className="prov">
      {source.toUpperCase()}
      {layer ? ` · layer ${layer}` : ""}
      {handles.length ? ` · entities ${handles.slice(0, 4).join(", ")}${handles.length > 4 ? "…" : ""}` : ""}
      {" · confidence "}
      {Math.round(conf * 100)}%
    </div>
  );
}

// ---------------------------------------------------------------- rooms

function Rooms({ b }: { b: Building }) {
  const { selection, select, setLevel } = useStore();
  const total = b.rooms.reduce((s, r) => s + r.area_m2, 0);
  if (!b.rooms.length) return <p className="muted">No closed rooms yet. Rooms appear when walls form a closed loop.</p>;
  const levels = [...(b.levels ?? [])].sort((x, y) => x.elevation - y.elevation);
  return (
    <>
      {levels.map((lv) => [
        levels.length > 1 && (
          <div key={`h${lv.id}`} className="label" style={{ marginTop: 6 }}>
            {lv.name} · {b.rooms.filter((r) => r.level === lv.id).reduce((s, r) => s + r.area_m2, 0).toFixed(1)} m²
          </div>
        ),
        ...[...b.rooms].filter((r) => r.level === lv.id).sort((x, y) => y.area_m2 - x.area_m2).map((r) => (
        <button key={r.id} className={`room-row ${selection === r.id ? "on" : ""}`} onClick={() => { setLevel(r.level); select(r.id); }}>
          <span style={{ display: "flex", gap: 10, alignItems: "center" }}>
            <span className="swatch" style={{ background: swatch(r.name) }} />
            {r.name}
          </span>
          <span className="mono muted">{r.area_m2.toFixed(1)} m²</span>
        </button>
      ))])}
      <div className="panel-head" style={{ borderTop: "1px solid var(--line)", paddingTop: 10 }}>
        <span className="label">Total carpet area</span>
        <span className="mono">{total.toFixed(1)} m² · {(total * 10.764).toFixed(0)} sq ft</span>
      </div>
    </>
  );
}

function swatch(name: string) {
  if (/bed|master|guest|study|dress/i.test(name)) return "#efe1cd";
  if (/bath|toilet|wc|wash|utility|laundry/i.test(name)) return "#dfeaf0";
  if (/kitchen|dining|store|pooja|puja/i.test(name)) return "#f3eadb";
  return "#ece8e0";
}

function FacadePicker({ b }: { b: Building }) {
  const { run } = useStore();
  const [list, setList] = useState<Facade[]>([]);
  useEffect(() => {
    api.facades().then(setList, () => undefined);
  }, []);
  return (
    <>
      <div className="panel-head" style={{ borderTop: "1px solid var(--line)", paddingTop: 12 }}>
        <h3>Outside</h3>
      </div>
      <div className="style-grid">
        <button className={`style-card ${!b.finishes.facade ? "on" : ""}`}
          onClick={() => b.finishes.facade && void run("set_facade", { facade: null })}>
          <b>Plain</b>
          <span>Walls as drawn, no roof details.</span>
        </button>
        {list.map((f) => (
          <button key={f.id} className={`style-card ${b.finishes.facade === f.id ? "on" : ""}`}
            onClick={() => b.finishes.facade !== f.id && void run("set_facade", { facade: f.id })}>
            <b>{f.name}</b>
            <span>{f.blurb}</span>
          </button>
        ))}
      </div>
      <label className="check" title={b.site ? "" : "Set the plot in the Project tab first"}>
        <input type="checkbox" checked={b.finishes.landscape} disabled={!b.site}
          onChange={(e) => void run("set_facade", { landscape: e.target.checked })} />
        Garden, compound wall and gate{!b.site && <span className="faint"> (set the plot first)</span>}
      </label>
    </>
  );
}
