// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
// Mirrors engine/civilplan_engine/cbr/models.py (mm, plan y-up).

export type Point = [number, number];
export type ValueStatus = "measured" | "inferred" | "confirmed" | "user";

export interface Provenance {
  source: string;
  layer: string | null;
  handles: string[];
  note: string | null;
}

export interface Settings {
  wall_height: number;
  door_height: number;
  window_sill: number;
  window_height: number;
  slab_thickness: number;
  default_wall_thickness: number;
}

export interface Wall {
  id: string;
  level: string;
  start: Point;
  end: Point;
  thickness: number;
  height: number;
  status: Record<string, ValueStatus>;
  confidence: number;
  provenance: Provenance;
}

export type OpeningKind = "door" | "window" | "void";

export interface Opening {
  id: string;
  wall_id: string;
  kind: OpeningKind;
  offset: number;
  width: number;
  height: number;
  sill: number;
  hinge: "start" | "end";
  swing: "left" | "right";
  status: Record<string, ValueStatus>;
  confidence: number;
  provenance: Provenance;
}

export interface Furniture {
  id: string;
  level: string;
  asset: string;
  room_id: string | null;
  position: Point;
  rotation: number;
  size: [number, number, number];
  status: ValueStatus;
  provenance: Provenance;
}

export interface Stair {
  id: string;
  level: string;
  kind: "straight" | "dogleg";
  position: Point;
  rotation: number;
  width: number;
  length: number;
  treads: number;
  status: Record<string, ValueStatus>;
  confidence: number;
  provenance: Provenance;
}

export interface Finishes {
  style: string;
  lighting: string;
  facade: string | null;
  landscape: boolean;
  rooms: Record<string, { floor: string | null; walls: string | null }>;
}

export interface Room {
  id: string;
  level: string;
  name: string;
  polygon: Point[];
  area_m2: number;
  name_status: ValueStatus;
  confidence: number;
}

export interface Issue {
  id: string;
  severity: "error" | "warning" | "info";
  code: string;
  message: string;
  element_ids: string[];
  fix: { op: string; params: Record<string, unknown> } | null;
}

export interface Level {
  id: string;
  name: string;
  elevation: number;
}

export type Side = "top" | "bottom" | "left" | "right";

export interface Site {
  width: number;
  depth: number;
  origin: Point;
  road_sides: Side[];
  road_width: number;
  north_deg: number;
}

export interface Building {
  id: string;
  name: string;
  created_at: string;
  updated_at: string;
  revision: number;
  settings: Settings;
  levels: Level[];
  site: Site | null;
  estimate: { pack: string; overrides: Record<string, number> };
  checks: { bylaw_pack: string; bylaw_overrides: Record<string, number>; vastu: boolean };
  title_block: { client: string; site_address: string; job_no: string };
  branch_of: { parent_id: string; parent_name: string; option: string; from: string } | null;
  walls: Wall[];
  openings: Opening[];
  rooms: Room[];
  furniture: Furniture[];
  stairs: Stair[];
  finishes: Finishes;
  issues: Issue[];
  source: {
    filename: string | null;
    kind: string | null;
    units: string;
    units_status: ValueStatus;
    scale_note: string | null;
    notes: string[];
    origin_offset: Point;
    underlay: { w: number; h: number; mm_per_px: number; ox: number; oy: number } | null;
    reader: string | null;
  };
}

export interface ProjectSummary {
  id: string;
  name: string;
  updated_at: string;
  created_at: string;
  walls: number;
  rooms: number;
  source: string | null;
  area_m2: number;
  open_issues: number;
  floors: number;
  branch_of: { parent_id: string; parent_name: string; option: string } | null;
}

export type Tier = "lite" | "standard" | "pro" | "ultra";

export interface Profile {
  tier: Tier;
  auto_tier: Tier;
  override: Tier | null;
  reasons: string[];
  machine: {
    os: string;
    os_version: string;
    cpu: string;
    cpu_cores_physical: number;
    ram_gb: number;
    ram_available_gb: number;
    gpu: { vendor: string; model: string; vram_gb: number | null; cores: number | null; api: string | null };
    unified_memory: boolean;
    disk_free_gb: number;
    battery: { percent: number; plugged_in: boolean } | null;
    blender: { path: string; version: string } | null;
    ollama: boolean;
  };
  benchmark: { matmul_ms: number; geometry_ms: number; score: number } | null;
  settings: {
    viewer: { max_pixel_ratio: number; antialias: boolean; shadows: boolean; shadow_map_size: number; ssao: boolean };
    assets: { lods: string[]; texture_max: number; floor_texture_px: number; segments: number };
    lighting: string;
    video: { default: string; hq: string | null };
    ai: Record<string, string | null>;
    jobs: { max_heavy_parallel: number; memory_guard: boolean };
  };
}

export interface History {
  head: number;
  can_undo: boolean;
  can_redo: boolean;
  items: { rev: number; op: string; params: Record<string, unknown>; ts: string; actor: string }[];
}

export interface AssetInfo {
  id: string;
  name: string;
  category: string;
  room_types: string[];
  real_size_mm: [number, number, number];
  resizable: boolean;
  licence: string;
  source: string;
}

export interface Swatch {
  id: string;
  name: string;
  rgb: [number, number, number];
}

export interface Catalogue {
  assets: AssetInfo[];
  asset_overrides: string[];
  asset_folder: string;
  styles: { id: string; name: string; blurb: string }[];
  lighting: { id: string; name: string }[];
  floors: Swatch[];
  paints: Swatch[];
}

export type TourFrame = [number, number, number, number, number, number];

export interface Tour {
  fps: number;
  frames: TourFrame[];
  chapters: { frame: number; title: string }[];
  duration: number;
}

export interface CameraPreset {
  id: string;
  title: string;
  hide: string[];
  fov: number;
  camera: TourFrame;
}

export type RenderStatus = "receiving" | "queued" | "running" | "encoding" | "done" | "failed" | "cancelled";

export interface RenderJob {
  id: string;
  project: string;
  revision: number;
  kind: "still" | "video" | "capture" | "board";
  engine: "eevee" | "cycles" | "browser";
  variants?: string[];
  title: string;
  width: number;
  height: number;
  samples: number;
  fps: number;
  frames_total: number;
  lighting: string;
  style: string;
  status: RenderStatus;
  progress: number;
  created: number;
  started: number | null;
  finished: number | null;
  estimate_s: number;
  eta_s: number | null;
  outputs: { name: string; type: "image" | "video"; size_mb?: number }[];
  thumb?: string;
  error: string | null;
}

export interface Saved {
  path: string;
  folder: string;
  size_mb: number;
}

export interface EstimateRow {
  code: string;
  description: string;
  unit: string;
  qty: number;
  rate: number;
  amount: number;
  rate_source: "pack" | "yours";
  per_level: Record<string, number>;
}

export interface Estimate {
  pack: string;
  pack_name: string;
  pack_note: string;
  currency: string;
  levels: { id: string; name: string }[];
  rows: EstimateRow[];
  subtotal: number;
  contingency_pct: number;
  contingency: number;
  total: number;
  built_up_m2: number;
  per_m2: number | null;
  excluded: string;
}

export interface CheckItem {
  group: string;
  title: string;
  required: string;
  actual: string;
  status: "pass" | "fail" | "na";
  note: string;
  element_ids: string[];
  level: string | null;
}

export interface Checks {
  bylaws: {
    pack: string;
    pack_name: string;
    note: string;
    values: { key: string; label: string; value: number; yours: boolean }[];
    items: CheckItem[];
    counts: { pass: number; fail: number; na: number };
    disclaimer: string;
  };
  vastu:
    | { enabled: false }
    | {
        enabled: true;
        north_deg: number;
        north_set: boolean;
        score: number | null;
        note: string;
        items: { room_id: string; name: string; level: string; kind: string; zone: string; zone_name: string; score: number; tip: string }[];
      };
}

export interface Version {
  id: number;
  name: string;
  rev: number;
  ts: string;
  rooms: number;
  floors: number;
  area_m2: number;
}

export interface Diff {
  walls: { added: string[]; removed: string[]; changed: string[] };
  openings: { added: string[]; removed: string[]; changed: string[] };
  furniture: { added: number; removed: number; moved: number };
  rooms: { floor: string; name: string; before: number | null; after: number | null }[];
  floors: { added: string[]; removed: string[] };
  carpet_m2: { before: number; after: number };
  cost: { before: number; after: number } | null;
  overlay: { id: string; level: string; start: Point; end: Point; thickness: number; kind: "removed" | "before" }[];
  changes: number;
}

export type ExportKind = "dxf" | "dwg" | "ifc" | "pdf" | "xlsx" | "csv";

// ---- R7: AI design

export interface Brief {
  plot_w: number; // mm
  plot_d: number;
  facing: string;
  bhk: number;
  floors: number;
  vastu: boolean;
  parking: boolean;
  pooja: boolean;
  study: boolean;
  style: string;
  facade: string;
  name: string;
  bylaw_pack: string;
  setbacks: { front?: number; rear?: number; side?: number } | null; // metres; null = from the rules
}

export interface DesignOption {
  key: string;
  title: string;
  building: Building;
  summary: {
    carpet_m2: number;
    built_up_m2: number;
    footprint: string;
    floors: number;
    rooms: { name: string; level: string; area_m2: number }[];
    vastu: number | null;
    score: number;
    why: string[];
    notes: string[];
  };
}

export interface Facade {
  id: string;
  name: string;
  blurb: string;
  roof: "flat" | "hip";
}

export interface AssistantSettings {
  provider: "auto" | "claude" | "ollama" | "rules";
  ollama_model: string | null;
  claude_model: string;
  claude_models: Record<string, string>;
  key_saved: boolean;
  providers: {
    claude: { ready: boolean; model: string };
    ollama: { ready: boolean; models: string[]; model: string | null };
    rules: { ready: boolean };
  };
}

export interface AssistantPreview {
  token: string | null;
  reply: string;
  provider: string;
  notes: string[];
  actions: Record<string, unknown>[];
  done: string[];
  problems: string[];
  jobs: { kind: string; vary: string }[];
  diff: Diff | null;
  base_revision: number;
  level: string;
  step_count: number;
}
