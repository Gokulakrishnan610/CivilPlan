// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import type {
  AssistantPreview,
  AssistantSettings,
  Brief,
  Building,
  DesignOption,
  Facade,
  CameraPreset,
  Catalogue,
  Checks,
  Diff,
  Estimate,
  ExportKind,
  History,
  Profile,
  ProjectSummary,
  RenderJob,
  Saved,
  Tier,
  Tour,
  Version,
} from "./types";

export const ENGINE_URL: string =
  (import.meta.env.VITE_ENGINE_URL as string | undefined) ?? "http://127.0.0.1:8765";

export class EngineError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(ENGINE_URL + path, init);
  } catch {
    throw new EngineError("The CivilPlan engine isn't running.", 0);
  }
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const body = await res.json();
      msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    throw new EngineError(msg, res.status);
  }
  return res.json() as Promise<T>;
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  health: () => call<{ ok: boolean; version: string; data_dir: string }>("/health"),
  profile: (refresh = false) => call<Profile>(`/system/profile${refresh ? "?refresh=true" : ""}`),
  setTier: (tier: Tier | null) =>
    call<Profile>("/system/profile", { ...json({ tier }), method: "PUT" }),
  projects: () => call<{ projects: ProjectSummary[] }>("/projects").then((r) => r.projects),
  importFile: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return call<Building>("/projects/import", { method: "POST", body: fd });
  },
  sample: () => call<Building>("/projects/sample", { method: "POST" }),
  empty: (name: string) => call<Building>("/projects/empty", json({ name })),
  get: (id: string) => call<Building>(`/projects/${id}`),
  remove: (id: string) => call<{ ok: boolean }>(`/projects/${id}`, { method: "DELETE" }),
  command: (id: string, op: string, params: Record<string, unknown>) =>
    call<Building>(`/projects/${id}/commands`, json({ op, params })),
  undo: (id: string) => call<Building>(`/projects/${id}/undo`, { method: "POST" }),
  redo: (id: string) => call<Building>(`/projects/${id}/redo`, { method: "POST" }),
  history: (id: string) => call<History>(`/projects/${id}/history`),
  // rev numbers are reused after undo + new edit, so add a fingerprint of the geometry
  glbUrl: (b: Building) => `${ENGINE_URL}/projects/${b.id}/model.glb?rev=${b.revision}&g=${fingerprint(b)}`,
  catalogue: () => call<Catalogue>("/catalogue"),
  underlayUrl: (id: string) => `${ENGINE_URL}/projects/${id}/underlay.png`,
  trace: (id: string, point: [number, number]) =>
    call<{ start: [number, number]; end: [number, number]; thickness: number }>(`/projects/${id}/trace`, json({ point })),
  tour: (id: string, fps = 30, pace = "standard") => call<Tour>(`/projects/${id}/tour?fps=${fps}&pace=${pace}`),
  cameras: (id: string) => call<{ cameras: CameraPreset[] }>(`/projects/${id}/cameras`).then((r) => r.cameras),
  renders: (id: string) => call<{ renders: RenderJob[] }>(`/projects/${id}/renders`).then((r) => r.renders),
  render: (id: string, req: Record<string, unknown>) => call<RenderJob>(`/projects/${id}/renders`, json(req)),
  cancelRender: (id: string, jid: string) => call<RenderJob>(`/projects/${id}/renders/${jid}/cancel`, { method: "POST" }),
  deleteRender: (id: string, jid: string) => call<{ ok: boolean }>(`/projects/${id}/renders/${jid}`, { method: "DELETE" }),
  sendFrames: (id: string, jid: string, start: number, blobs: Blob[]) => {
    const fd = new FormData();
    blobs.forEach((b, i) => fd.append(`f${i}`, b, `f${start + i}.jpg`));
    return call<RenderJob>(`/projects/${id}/renders/${jid}/frames?start=${start}`, { method: "POST", body: fd });
  },
  finishCapture: (id: string, jid: string) => call<RenderJob>(`/projects/${id}/renders/${jid}/finish`, { method: "POST" }),
  renderFileUrl: (id: string, j: RenderJob, name: string) => `${ENGINE_URL}/projects/${id}/renders/${j.id}/files/${name}?t=${j.finished ?? 0}`,
  save: (id: string, what: "glb" | "json" | "render" | "package" | ExportKind, render_id?: string) =>
    call<Saved>(`/projects/${id}/save`, json({ what, render_id })),
  estimate: (id: string) => call<Estimate>(`/projects/${id}/estimate`),
  ratePacks: () =>
    call<{ packs: { id: string; name: string; note: string }[]; items: { code: string; description: string; unit: string }[] }>(
      "/rate-packs",
    ),
  uploadRates: (id: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return call<{ updated: number; building: Building }>(`/projects/${id}/estimate/rates`, { method: "POST", body: fd });
  },
  checks: (id: string) => call<Checks>(`/projects/${id}/checks`),
  bylawPacks: () => call<{ packs: { id: string; name: string; note: string }[] }>("/bylaw-packs"),
  dwg: () => call<{ name: string | null; read: boolean; write: boolean; help?: string }>("/system/dwg"),
  engineer: () => call<Record<"firm" | "engineer" | "licence" | "contact", string>>("/system/engineer"),
  setEngineer: (v: Record<string, string>) => call<Record<string, string>>("/system/engineer", { ...json(v), method: "PUT" }),
  levelFrom: (id: string, other: string) => call<Building>(`/projects/${id}/levels/from/${other}`, { method: "POST" }),
  versions: (id: string) => call<{ versions: Version[] }>(`/projects/${id}/versions`).then((r) => r.versions),
  saveVersion: (id: string, name: string) => call<Version>(`/projects/${id}/versions`, json({ name })),
  restoreVersion: (id: string, vid: number) => call<Building>(`/projects/${id}/versions/${vid}/restore`, { method: "POST" }),
  deleteVersion: (id: string, vid: number) => call<{ ok: boolean }>(`/projects/${id}/versions/${vid}`, { method: "DELETE" }),
  makeOption: (id: string, name: string, version_id?: number) =>
    call<Building>(`/projects/${id}/options`, json({ name, version_id })),
  adopt: (id: string) => call<Building>(`/projects/${id}/adopt`, { method: "POST" }),
  compare: (id: string, q: { version?: number; other?: string }) =>
    call<Diff>(`/projects/${id}/compare?` + new URLSearchParams(Object.entries(q).map(([k, v]) => [k, String(v)]))),
  reveal: (path: string) => call<{ ok: boolean }>("/system/reveal", json({ path })),
  // R7
  parseBrief: (text: string, brief?: Brief) =>
    call<{ brief: Brief; understood: string[]; ai: string | null }>("/design/parse", json({ text, brief })),
  generate: (brief: Brief, count = 4) =>
    call<{ token: string; brief: Brief; options: DesignOption[] }>("/design/generate", json({ brief, count })),
  createDesign: (token: string, keys: string[], name?: string) =>
    call<{ project: Building; created: string[] }>("/design/create", json({ token, keys, name })),
  setbacks: (plotW: number, pack = "sample_residential") =>
    call<{ front: number; rear: number; side: number; tier: string | null; pack_name: string }>(
      `/design/setbacks?plot_w=${plotW}&pack=${pack}`),
  facades: () => call<{ facades: Facade[] }>("/facades").then((r) => r.facades),
  bimApps: () => call<{ apps: { id: string; name: string; kind: string }[] }>("/system/bim-apps").then((r) => r.apps),
  openIn: (id: string, app: string) => call<{ ok: boolean; path: string; app: string }>(`/projects/${id}/open-in`, json({ app })),
  warmAssistant: () => call<{ ok: boolean }>("/system/assistant/warm", { method: "POST" }),
  assistantSettings: () => call<AssistantSettings>("/system/assistant"),
  setAssistant: (v: Partial<{ provider: string; ollama_model: string; claude_model: string; anthropic_api_key: string }>) =>
    call<AssistantSettings>("/system/assistant", { ...json(v), method: "PUT" }),
  ask: (id: string, message: string, history: { role: string; text: string }[], level: string) =>
    call<AssistantPreview>(`/projects/${id}/assistant`, json({ message, history, level })),
  applySuggestion: (id: string, token: string) =>
    call<{ building: Building; jobs: import("./types").RenderJob[] }>(`/projects/${id}/assistant/${token}/apply`, { method: "POST" }),
};

/** Cheap FNV-1a hash of everything that shapes the 3D model. */
function fingerprint(b: Building): string {
  const src = JSON.stringify([b.walls, b.openings, b.rooms.map((r) => [r.id, r.name]), b.settings, b.furniture, b.finishes,
    b.levels, b.stairs, b.site]);
  let h = 0x811c9dc5;
  for (let i = 0; i < src.length; i++) h = Math.imul(h ^ src.charCodeAt(i), 0x01000193);
  return (h >>> 0).toString(36);
}
