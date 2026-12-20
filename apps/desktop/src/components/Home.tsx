// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import { useRef, useState } from "react";
import { useStore } from "../lib/store";
import type { Profile, Tier } from "../lib/types";
import { DesignStudio } from "./DesignStudio";
import { Icon } from "./Icon";

const TIER_TEXT: Record<Tier, string> = {
  lite: "Light assets, real-time lighting, 720p browser-captured video.",
  standard: "Mid-detail assets, shadows, 1080p browser video; Eevee HQ video on request.",
  pro: "High-detail assets, baked lighting, Eevee 1080p video, Cycles finals.",
  ultra: "Full quality everywhere, Cycles video, large local AI models.",
};

export function Home() {
  const { projects, profile, openProject, openSample, newEmpty, importFile, deleteProject } = useStore();
  const [over, setOver] = useState(false);
  const [studio, setStudio] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const onFiles = (files: FileList | null) => {
    const f = files?.[0];
    if (f) void importFile(f);
  };

  if (studio) return <div className="home"><DesignStudio onClose={() => setStudio(false)} /></div>;

  return (
    <div className="home">
      <header className="home-head">
        <div>
          <div className="brand">
            <div className="brand-mark">
              <svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="#ff5a1f" strokeWidth="2">
                <path d="M3 17V8l7-5 7 5v9H3zM3 12h14M10 12v5" />
              </svg>
            </div>
            <span className="label" style={{ color: "var(--ink)" }}>
              CivilPlan · Plan to 3D
            </span>
          </div>
          <h1>From drawing to walkable house.</h1>
          <p className="lede">
            Upload a floor plan. CivilPlan reads walls, doors, windows and rooms, asks you only about what it had to
            assume, and builds a 3D model your client can walk through.
          </p>
        </div>
      </header>

      <div className="home-grid">
        <div>
          <div
            className={`drop ${over ? "over" : ""}`}
            onDragOver={(e) => {
              e.preventDefault();
              setOver(true);
            }}
            onDragLeave={() => setOver(false)}
            onDrop={(e) => {
              e.preventDefault();
              setOver(false);
              onFiles(e.dataTransfer.files);
            }}
          >
            <div className="label">Start a project</div>
            <h2>Drop a floor plan here</h2>
            <div className="formats">
              <span className="chip">DXF</span>
              <span className="chip">PDF (vector or scanned)</span>
              <span className="chip">Photo / image</span>
              <span className="chip">DWG (with ODA converter)</span>
              <span className="chip">IFC</span>
            </div>
            <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 6 }}>
              <button className="btn primary" onClick={() => input.current?.click()}>
                <Icon name="upload" /> Choose file
              </button>
              <button className="btn" onClick={() => void openSample()}>
                <Icon name="house" /> Open sample house
              </button>
              <button className="btn" onClick={() => setStudio(true)}>
                <Icon name="sparkle" /> Design from a brief
              </button>
              <button className="btn ghost" onClick={() => void newEmpty()}>
                <Icon name="plus" /> Draw from scratch
              </button>
            </div>
            <input
              ref={input}
              type="file"
              accept=".dxf,.pdf,.dwg,.ifc,.png,.jpg,.jpeg,.webp,.tif,.tiff,.bmp,.heic,.heif"
              hidden
              onChange={(e) => {
                onFiles(e.target.files);
                e.target.value = "";
              }}
            />
            <p className="faint" style={{ margin: 0, fontSize: 13 }}>
              Everything runs on this computer. Your drawings are not uploaded anywhere.
            </p>
          </div>

          <div className="section-title">
            <div className="label">Recent projects</div>
            <span className="faint mono" style={{ fontSize: 12 }}>
              {projects.length}
            </span>
          </div>
          {projects.length === 0 ? (
            <p className="muted">No projects yet. Open the sample house to see how it works.</p>
          ) : (
            <div className="projects">
              {projects.map((p) => (
                <div key={p.id} className="pcard" role="button" tabIndex={0}
                  onClick={() => void openProject(p.id)}
                  onKeyDown={(e) => e.key === "Enter" && void openProject(p.id)}>
                  <h3>{p.name}</h3>
                  <div className="stats">
                    <span>{p.area_m2} m²</span>
                    {p.floors > 1 && <span> · {p.floors} floors</span>}
                    {p.branch_of && <span className="faint" title={`An option of ${p.branch_of.parent_name}`}>· option</span>}
                    <span>{p.rooms} rooms</span>
                    <span>{p.walls} walls</span>
                  </div>
                  <div className="faint" style={{ fontSize: 12.5 }}>
                    {p.source === "generated" ? "AI design" : (p.source ?? "").toUpperCase() || "—"} · {new Date(p.updated_at).toLocaleString()}
                    {p.open_issues > 0 && <span style={{ color: "var(--warn)" }}> · {p.open_issues} to check</span>}
                  </div>
                  <button
                    className="icon-btn del"
                    aria-label={`Delete ${p.name}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      if (confirm(`Delete "${p.name}"? This removes it and its history from this computer.`))
                        void deleteProject(p.id);
                    }}
                  >
                    <Icon name="trash" size={16} />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>

        <ProfileCard profile={profile} />
      </div>
    </div>
  );
}

function ProfileCard({ profile }: { profile: Profile | null }) {
  const { setTier, refreshProfile } = useStore();
  if (!profile) {
    return (
      <div className="card">
        <div className="label">This computer</div>
        <p className="muted">Measuring your hardware…</p>
      </div>
    );
  }
  const m = profile.machine;
  const tiers: Tier[] = ["lite", "standard", "pro", "ultra"];
  return (
    <div className="card">
      <div className="panel-head">
        <div className="label">This computer</div>
        <button className="icon-btn" aria-label="Measure again" title="Measure again" onClick={() => void refreshProfile()}>
          <Icon name="refresh" size={16} />
        </button>
      </div>
      <div style={{ margin: "10px 0 6px" }}>
        <span className="tier">
          <span className="dot" /> {profile.tier}
        </span>
        {profile.override && <span className="faint" style={{ marginLeft: 8, fontSize: 12 }}>set by you</span>}
      </div>
      <p className="muted" style={{ margin: "8px 0 0", fontSize: 13.5 }}>{TIER_TEXT[profile.tier]}</p>
      <dl className="kv">
        <dt>Chip</dt>
        <dd>{m.cpu}{m.gpu.cores ? ` · ${m.gpu.cores}-core GPU` : ""}</dd>
        <dt>Memory</dt>
        <dd>
          {m.ram_gb} GB{m.unified_memory ? " unified" : ""} · {m.ram_available_gb} GB free now
        </dd>
        <dt>Disk free</dt>
        <dd>{m.disk_free_gb} GB</dd>
        <dt>Power</dt>
        <dd>{m.battery ? `${m.battery.plugged_in ? "Plugged in" : "Battery"} · ${m.battery.percent}%` : "Mains"}</dd>
        <dt>Blender</dt>
        <dd>{m.blender ? m.blender.version : "Not found (needed from R2 for renders)"}</dd>
        {profile.benchmark && (
          <>
            <dt>Speed score</dt>
            <dd className="mono">{profile.benchmark.score} <span className="faint">(M2 8 GB = 100)</span></dd>
          </>
        )}
      </dl>
      <div className="label" style={{ marginBottom: 6 }}>Quality profile</div>
      <div className="seg" role="radiogroup" aria-label="Quality profile">
        <button role="radio" aria-checked={!profile.override} className={!profile.override ? "on" : ""}
          onClick={() => void setTier(null)}>
          Auto
        </button>
        {tiers.map((t) => (
          <button key={t} role="radio" aria-checked={profile.override === t}
            className={profile.override === t ? "on" : ""} onClick={() => void setTier(t)}>
            {t[0].toUpperCase() + t.slice(1)}
          </button>
        ))}
      </div>
      <ul className="reasons">
        {profile.reasons.map((r) => (
          <li key={r}>{r}</li>
        ))}
        {profile.settings.jobs.memory_guard && <li>8 GB memory guard on: heavy jobs run one at a time.</li>}
      </ul>
    </div>
  );
}
