// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import { create } from "zustand";
import { api, EngineError } from "./api";
import { sortedLevels } from "./geom";
import type { Building, Catalogue, Diff, ExportKind, History, Profile, ProjectSummary, Tier } from "./types";

export type View = "plan" | "3d" | "walk" | "render" | "estimate" | "checks";
export type Tool = "select" | "wall" | "door" | "window" | "stair" | "calibrate" | "trace";
type SaveWhat = "glb" | "json" | "render" | "package" | ExportKind;

interface Toast {
  id: number;
  kind: "error" | "info";
  text: string;
  action?: { label: string; run: () => void };
}

interface State {
  engineOnline: boolean | null;
  profile: Profile | null;
  catalogue: Catalogue | null;
  projects: ProjectSummary[];
  building: Building | null;
  history: History | null;
  selection: string | null;
  view: View;
  tool: Tool;
  heatmap: boolean;
  underlay: number; // opacity of the scanned drawing behind the plan (0 = hidden)
  level: string; // the floor being edited
  compare: { label: string; diff: Diff } | null;
  busy: string | null;
  toasts: Toast[];

  boot: () => Promise<void>;
  refreshProfile: () => Promise<void>;
  setTier: (t: Tier | null) => Promise<void>;
  loadProjects: () => Promise<void>;
  openProject: (id: string) => Promise<void>;
  closeProject: () => void;
  importFile: (f: File) => Promise<void>;
  openSample: () => Promise<void>;
  newEmpty: () => Promise<void>;
  deleteProject: (id: string) => Promise<void>;
  run: (op: string, params: Record<string, unknown>, busyLabel?: string) => Promise<boolean>;
  loadCatalogue: () => Promise<void>;
  undo: () => Promise<void>;
  redo: () => Promise<void>;
  select: (id: string | null) => void;
  setView: (v: View) => void;
  setTool: (t: Tool) => void;
  toggleHeatmap: () => void;
  setUnderlay: (v: number) => void;
  setLevel: (id: string) => void;
  setCompare: (c: { label: string; diff: Diff } | null) => void;
  replace: (b: Building) => Promise<void>;
  notify: (text: string, kind?: Toast["kind"], action?: Toast["action"]) => void;
  saveFile: (what: SaveWhat, renderId?: string) => Promise<void>;
  dismiss: (id: number) => void;
}

let toastId = 0;

export const useStore = create<State>((set, get) => {
  const fail = (e: unknown) => {
    const msg = e instanceof Error ? e.message : String(e);
    if (e instanceof EngineError && e.status === 0) set({ engineOnline: false });
    get().notify(msg, "error");
  };

  const withBusy = async <T,>(label: string, fn: () => Promise<T>): Promise<T | undefined> => {
    set({ busy: label });
    try {
      return await fn();
    } catch (e) {
      fail(e);
      return undefined;
    } finally {
      set({ busy: null });
    }
  };

  const afterChange = async (b: Building) => {
    const sel = get().selection;
    const still =
      sel &&
      (b.walls.some((w) => w.id === sel) ||
        b.openings.some((o) => o.id === sel) ||
        b.rooms.some((r) => r.id === sel) ||
        b.furniture.some((f) => f.id === sel) ||
        b.stairs.some((s) => s.id === sel));
    const lv = sortedLevels(b);
    const level = lv.some((l) => l.id === get().level) ? get().level : lv[0].id;
    const sameProject = get().building?.id === b.id;
    set({ building: b, selection: still ? sel : null, level, compare: sameProject ? get().compare : null });
    try {
      set({ history: await api.history(b.id) });
    } catch {
      /* history is non-critical */
    }
  };

  return {
    engineOnline: null,
    profile: null,
    catalogue: null,
    projects: [],
    building: null,
    history: null,
    selection: null,
    view: "plan",
    tool: "select",
    heatmap: false,
    underlay: 0.55,
    level: "L0",
    compare: null,
    busy: null,
    toasts: [],

    boot: async () => {
      try {
        await api.health();
        set({ engineOnline: true });
      } catch {
        set({ engineOnline: false });
        return;
      }
      await Promise.all([get().loadProjects(), get().refreshProfile(), get().loadCatalogue()]);
    },
    loadCatalogue: async () => {
      try {
        set({ catalogue: await api.catalogue() });
      } catch (e) {
        fail(e);
      }
    },
    refreshProfile: async () => {
      try {
        set({ profile: await api.profile(get().profile !== null) });
      } catch (e) {
        fail(e);
      }
    },
    setTier: async (t) => {
      const p = await withBusy("Updating quality profile…", () => api.setTier(t));
      if (p) set({ profile: p });
    },
    loadProjects: async () => {
      try {
        set({ projects: await api.projects() });
      } catch (e) {
        fail(e);
      }
    },
    openProject: async (id) => {
      const b = await withBusy("Opening project…", () => api.get(id));
      if (b) {
        set({ view: "plan", tool: "select", selection: null, level: sortedLevels(b)[0].id, compare: null });
        await afterChange(b);
      }
    },
    closeProject: () => {
      set({ building: null, history: null, selection: null, compare: null });
      void get().loadProjects();
    },
    importFile: async (f) => {
      const b = await withBusy(`Reading ${f.name}…`, () => api.importFile(f));
      if (b) {
        set({ view: "plan", tool: "select", selection: null });
        await afterChange(b);
        const more = (b as Building & { siblings?: { id: string; name: string }[] }).siblings ?? [];
        if (more.length) {
          get().notify(
            `This sheet has ${more.length + 1} plans. Each is its own project: ${more.map((m) => m.name).join(", ")}.`,
            "info",
            {
              label: "Stack as floors",
              run: () =>
                void (async () => {
                  let cur: Building | undefined = b;
                  for (const m of more) cur = await withBusy("Adding floor…", () => api.levelFrom(b.id, m.id));
                  if (cur) {
                    await afterChange(cur);
                    get().notify(`${more.length} plan${more.length > 1 ? "s" : ""} added as upper floors. The separate projects are still on the home screen.`);
                  }
                })(),
            },
          );
        }
      }
    },
    openSample: async () => {
      const b = await withBusy("Building the sample house…", () => api.sample());
      if (b) {
        set({ view: "plan", tool: "select", selection: null });
        await afterChange(b);
      }
    },
    newEmpty: async () => {
      const b = await withBusy("Creating project…", () => api.empty("Untitled project"));
      if (b) {
        set({ view: "plan", tool: "wall", selection: null });
        await afterChange(b);
      }
    },
    deleteProject: async (id) => {
      await withBusy("Deleting…", () => api.remove(id));
      await get().loadProjects();
    },
    run: async (op, params, busyLabel) => {
      const b = get().building;
      if (!b) return false;
      if (busyLabel) set({ busy: busyLabel });
      try {
        await afterChange(await api.command(b.id, op, params));
        return true;
      } catch (e) {
        fail(e);
        return false;
      } finally {
        if (busyLabel) set({ busy: null });
      }
    },
    undo: async () => {
      const b = get().building;
      if (b && get().history?.can_undo) {
        try {
          await afterChange(await api.undo(b.id));
        } catch (e) {
          fail(e);
        }
      }
    },
    redo: async () => {
      const b = get().building;
      if (b && get().history?.can_redo) {
        try {
          await afterChange(await api.redo(b.id));
        } catch (e) {
          fail(e);
        }
      }
    },
    select: (id) => set({ selection: id }),
    setView: (v) => set({ view: v, tool: v === "plan" ? get().tool : "select" }),
    setTool: (t) => set({ tool: t, view: "plan" }),
    toggleHeatmap: () => set({ heatmap: !get().heatmap }),
    setUnderlay: (v) => set({ underlay: v }),
    setLevel: (id) => set({ level: id, selection: null }),
    setCompare: (c) => set({ compare: c }),
    replace: async (b) => afterChange(b),
    notify: (text, kind = "info", action) => {
      const id = ++toastId;
      set({ toasts: [...get().toasts, { id, kind, text, action }] });
      setTimeout(() => get().dismiss(id), kind === "error" ? 7000 : action ? 9000 : 3500);
    },
    saveFile: async (what, renderId) => {
      const b = get().building;
      if (!b) return;
      const label = {
        glb: "Saving 3D model…", json: "Saving building data…", render: "Saving…", package: "Building the client package…",
        dxf: "Writing DXF…", dwg: "Converting to DWG…", ifc: "Writing IFC…", pdf: "Drawing the sheets…",
        xlsx: "Writing the estimate…", csv: "Writing the estimate…",
      }[what];
      const r = await withBusy(label, () => api.save(b.id, what, renderId));
      if (r) {
        const file = r.path.split(/[\\/]/).pop();
        get().notify(`Saved ${file} (${r.size_mb} MB) to Downloads › CivilPlan Exports`, "info", {
          label: "Show",
          run: () => void api.reveal(r.path).catch(fail),
        });
      }
    },
    dismiss: (id) => set({ toasts: get().toasts.filter((t) => t.id !== id) }),
  };
});

export function findElement(b: Building, id: string | null) {
  if (!id) return null;
  const w = b.walls.find((x) => x.id === id);
  if (w) return { type: "wall" as const, el: w };
  const o = b.openings.find((x) => x.id === id);
  if (o) return { type: "opening" as const, el: o };
  const r = b.rooms.find((x) => x.id === id);
  if (r) return { type: "room" as const, el: r };
  const f = b.furniture.find((x) => x.id === id);
  if (f) return { type: "furniture" as const, el: f };
  const st = b.stairs.find((x) => x.id === id);
  if (st) return { type: "stair" as const, el: st };
  return null;
}
