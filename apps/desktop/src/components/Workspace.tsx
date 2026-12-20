// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import { lazy, Suspense, useEffect, useState } from "react";
import { api } from "../lib/api";
import { sortedLevels } from "../lib/geom";
import { type Tool, type View, useStore } from "../lib/store";
import type { ExportKind } from "../lib/types";
import { Icon } from "./Icon";
import { PlanView } from "./PlanView";
import { SidePanel } from "./SidePanel";

const ModelView = lazy(() => import("./ModelView"));
const RenderStudio = lazy(() => import("./RenderStudio"));
const EstimateView = lazy(() => import("./EstimateView"));
const ChecksView = lazy(() => import("./ChecksView"));

const EXPORTS: { what: "glb" | "json" | ExportKind; label: string; hint: string }[] = [
  { what: "pdf", label: "Drawing sheets (PDF)", hint: "Plans, elevations, schedules and title block on A3" },
  { what: "dxf", label: "DXF (AutoCAD)", hint: "Layers A-WALL, A-DOOR, A-GLAZ, A-STRS, A-FURN, A-ANNO" },
  { what: "dwg", label: "DWG (AutoCAD)", hint: "Needs the free ODA File Converter on this computer" },
  { what: "ifc", label: "IFC4 (BIM)", hint: "Opens in FreeCAD, Blender + Bonsai, Revit, ArchiCAD, structural software" },
  { what: "xlsx", label: "Estimate (Excel)", hint: "Quantities and rates with live formulas" },
  { what: "csv", label: "Estimate (CSV)", hint: "Quantities, rates and amounts" },
  { what: "glb", label: "3D model (GLB)", hint: "For web viewers, AR and other 3D apps" },
  { what: "json", label: "Building data (JSON)", hint: "CivilPlan's own model" },
];

const TOOLS: { id: Tool; icon: string; tip: string; key: string }[] = [
  { id: "select", icon: "select", tip: "Select & move (V)", key: "v" },
  { id: "wall", icon: "wall", tip: "Draw wall (W)", key: "w" },
  { id: "door", icon: "door", tip: "Add door (D)", key: "d" },
  { id: "window", icon: "window", tip: "Add window (N)", key: "n" },
  { id: "stair", icon: "stair", tip: "Add stair (S)", key: "s" },
  { id: "calibrate", icon: "calibrate", tip: "Calibrate scale (C)", key: "c" },
  { id: "trace", icon: "trace", tip: "Trace wall from the scan (T)", key: "t" },
];

function shortFloor(name: string): string {
  const m: Record<string, string> = { "ground floor": "GF", "first floor": "FF", "second floor": "SF", "third floor": "TF",
    basement: "B", stilt: "Stilt", terrace: "Terr." };
  return m[name.toLowerCase()] ?? (name.length > 8 ? name.slice(0, 7) + "…" : name);
}

export function Workspace() {
  const { building, history, view, tool, heatmap, selection, underlay, level } = useStore();
  const { setView, setTool, undo, redo, closeProject, run, toggleHeatmap, select, saveFile, setUnderlay, setLevel, notify } = useStore();
  const [name, setName] = useState(building?.name ?? "");
  const [exportOpen, setExportOpen] = useState(false);
  const [bimApps, setBimApps] = useState<{ id: string; name: string; kind: string }[]>([]);
  useEffect(() => {
    if (!exportOpen) return;
    const close = (e: KeyboardEvent) => e.key === "Escape" && setExportOpen(false);
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [exportOpen]);
  useEffect(() => {
    api.bimApps().then(setBimApps, () => undefined);
  }, []);

  useEffect(() => setName(building?.name ?? ""), [building?.name]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (t.tagName === "INPUT" || t.tagName === "SELECT" || t.tagName === "TEXTAREA") return;
      const mod = e.metaKey || e.ctrlKey;
      if (mod && e.key.toLowerCase() === "z") {
        e.preventDefault();
        void (e.shiftKey ? redo() : undo());
        return;
      }
      if (mod && e.key.toLowerCase() === "y") {
        e.preventDefault();
        void redo();
        return;
      }
      if (useStore.getState().view !== "plan" || mod) return; // WASD belongs to walk mode
      const hit = TOOLS.find((x) => x.key === e.key.toLowerCase());
      if (hit && (hit.id !== "trace" || useStore.getState().building?.source.underlay)) setTool(hit.id);
      if (e.key === "Escape") {
        setTool("select");
        select(null);
      }
      const sel = useStore.getState().selection;
      if ((e.key === "Delete" || e.key === "Backspace") && sel) {
        e.preventDefault();
        if (sel.startsWith("r")) useStore.getState().notify("Rooms come from the walls around them. Delete or move a wall instead.");
        else void run("delete_element", { id: sel });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [undo, redo, setTool, select, run]);

  if (!building) return null;

  const commitName = () => {
    const n = name.trim();
    if (n && n !== building.name) void run("rename_project", { name: n });
    else setName(building.name);
  };

  return (
    <div className="ws">
      <div className="topbar">
        <button className="icon-btn" aria-label="Back to projects" title="Projects" onClick={closeProject}>
          <Icon name="back" />
        </button>
        <input className="name" value={name} aria-label="Project name" onChange={(e) => setName(e.target.value)}
          onBlur={commitName} onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} />
        <span className="faint mono hide-narrow" style={{ fontSize: 12 }}>
          rev {building.revision}
        </span>
        <button className="icon-btn" aria-label="Undo" title="Undo (⌘Z)" disabled={!history?.can_undo} onClick={() => void undo()}>
          <Icon name="undo" />
        </button>
        <button className="icon-btn" aria-label="Redo" title="Redo (⇧⌘Z)" disabled={!history?.can_redo} onClick={() => void redo()}>
          <Icon name="redo" />
        </button>
        <div className="spacer" />
        <div className="tabs" role="tablist">
          {(["plan", "3d", "walk", "render", "estimate", "checks"] as View[]).map((v) => (
            <button key={v} role="tab" aria-selected={view === v} className={view === v ? "on" : ""} onClick={() => setView(v)}>
              {{ plan: "Plan", "3d": "3D", walk: "Walk", render: "Render", estimate: "Estimate", checks: "Checks" }[v]}
            </button>
          ))}
        </div>
        <div className="spacer" />
        {(view === "plan" || view === "3d" || view === "walk") && (
          <div className="floors" role="tablist" aria-label="Floor">
            {[...sortedLevels(building)].reverse().map((l) => (
              <button key={l.id} role="tab" aria-selected={level === l.id} className={level === l.id ? "on" : ""}
                title={`${l.name} · +${(l.elevation / 1000).toFixed(2)} m`} onClick={() => setLevel(l.id)}>
                {shortFloor(l.name)}
              </button>
            ))}
            <button title="Add a floor on top (copies the outer walls and windows)" aria-label="Add floor"
              onClick={() => void run("add_level", { copy: "outline" }, "Adding a floor…").then((ok) => {
                if (ok) {
                  const lv = sortedLevels(useStore.getState().building!);
                  setLevel(lv[lv.length - 1].id);
                }
              })}>
              <Icon name="plus" size={13} />
            </button>
          </div>
        )}
        {view === "plan" && building.source.underlay && (
          <label className="btn sm scan-toggle" title="Show the scanned drawing behind the plan">
            <Icon name="scan" size={15} /> Scan
            <input type="range" min={0} max={1} step={0.05} value={underlay} aria-label="Scan opacity"
              onChange={(e) => setUnderlay(Number(e.target.value))} />
          </label>
        )}
        {view === "plan" && (
          <button className={`btn sm ${heatmap ? "dark" : ""}`} onClick={toggleHeatmap} title="Colour walls and openings by how sure the importer was">
            <Icon name="heat" size={15} /> Confidence
          </button>
        )}
        <div className="menu-wrap">
          <button className="btn sm" aria-haspopup="menu" aria-expanded={exportOpen} onClick={() => setExportOpen(!exportOpen)}
            title="Save to Downloads › CivilPlan Exports">
            <Icon name="download" size={15} /> Export
          </button>
          {exportOpen && (
            <>
              <div className="menu-scrim" onClick={() => setExportOpen(false)} />
              <div className="menu" role="menu">
                {EXPORTS.map((x) => (
                  <button key={x.what} role="menuitem" onClick={() => { setExportOpen(false); void saveFile(x.what); }}>
                    <b>{x.label}</b>
                    <span>{x.hint}</span>
                  </button>
                ))}
                {bimApps.length > 0 && <div className="menu-sep">Open in</div>}
                {bimApps.map((a) => (
                  <button key={a.id} role="menuitem" onClick={() => {
                    setExportOpen(false);
                    api.openIn(building.id, a.id).then((r) => notify(`Opening in ${r.app}…`),
                      (e) => notify(e instanceof Error ? e.message : String(e), "error"));
                  }}>
                    <b>{a.name}</b>
                    <span>{a.kind === "ifc" ? "Saves the IFC and opens it there" : "Saves the 3D model and opens it there"}</span>
                  </button>
                ))}
              </div>
            </>
          )}
        </div>
      </div>
      <div className="ws-body">
        <nav className="rail" aria-label="Tools">
          {TOOLS.filter((t) => t.id !== "trace" || building.source.underlay).map((t) => (
            <button key={t.id} className={`tool ${tool === t.id && view === "plan" ? "on" : ""}`} data-tip={t.tip}
              aria-label={t.tip} aria-pressed={tool === t.id} onClick={() => setTool(t.id)}>
              <Icon name={t.icon} />
            </button>
          ))}
          <div className="sep" />
          <button className="tool" data-tip="Delete selected (⌫)" aria-label="Delete selected"
            disabled={!selection || selection.startsWith("r")} onClick={() => selection && void run("delete_element", { id: selection })}>
            <Icon name="trash" />
          </button>
        </nav>
        <main className="stage">
          {view === "plan" ? (
            <PlanView />
          ) : view === "estimate" || view === "checks" ? (
            <Suspense fallback={<div className="loading3d">Loading…</div>}>
              {view === "estimate" ? <EstimateView /> : <ChecksView />}
            </Suspense>
          ) : view === "render" ? (
            <Suspense fallback={<div className="loading3d">Loading…</div>}>
              <RenderStudio />
            </Suspense>
          ) : (
            <Suspense fallback={<div className="loading3d">Loading 3D…</div>}>
              <ModelView walk={view === "walk"} />
            </Suspense>
          )}
        </main>
        <SidePanel />
      </div>
    </div>
  );
}
