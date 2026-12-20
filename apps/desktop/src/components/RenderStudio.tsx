// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import { Canvas, useThree } from "@react-three/fiber";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { api } from "../lib/api";
import { useStore } from "../lib/store";
import type { Building, CameraPreset, RenderJob, Tour } from "../lib/types";
import { Icon } from "./Icon";
import { applyFrame, Model, SceneLights } from "./ModelView";

const TERMINAL = ["done", "failed", "cancelled"];
const RES = { "720p": [1280, 720], "1080p": [1920, 1080] } as const;
type Res = keyof typeof RES;

/** Same calibration as engine/render/jobs.py (M2 8 GB = speed score 100). */
function estimate(engine: "eevee" | "cycles", w: number, h: number, samples: number, frames: number, score: number) {
  const px = (w * h) / (1920 * 1080);
  const speed = 100 / Math.max(score || 100, 10);
  const per = engine === "cycles" ? 197 * 1.3 * px * (samples / 128) * speed : 2.45 * 1.6 * px * (Math.max(samples, 4) / 64) * speed + 0.15;
  return per * frames + 20;
}

export function fmtDuration(s: number) {
  if (s < 60) return `${Math.max(1, Math.round(s))} s`;
  if (s < 3600) return `${Math.round(s / 60)} min`;
  const h = Math.floor(s / 3600);
  return `${h} h ${Math.round((s - h * 3600) / 60)} min`;
}

export default function RenderStudio() {
  const { building, profile, notify, saveFile } = useStore();
  const b = building!;
  const [jobs, setJobs] = useState<RenderJob[]>([]);
  const [cams, setCams] = useState<CameraPreset[]>([]);
  const [picked, setPicked] = useState<string[]>(["aerial"]);
  const [stillEngine, setStillEngine] = useState<"eevee" | "cycles">("cycles");
  const [tour, setTour] = useState<Tour | null>(null);
  const [pace, setPace] = useState("standard");
  const tier = profile?.tier ?? "standard";
  const [quickRes, setQuickRes] = useState<Res>(tier === "lite" ? "720p" : "1080p");
  const [hqRes, setHqRes] = useState<Res>(tier === "pro" || tier === "ultra" ? "1080p" : "720p");
  const [capture, setCapture] = useState<{ job: RenderJob; tour: Tour; w: number; h: number } | null>(null);
  const score = profile?.benchmark?.score ?? 100;
  const blender = profile?.machine.blender;

  const refresh = useCallback(async () => {
    try {
      setJobs(await api.renders(b.id));
    } catch {
      /* engine hiccup: try again next tick */
    }
  }, [b.id]);

  useEffect(() => {
    void refresh();
    void api.cameras(b.id).then(setCams).catch(() => setCams([]));
  }, [b.id, b.revision, refresh]);
  useEffect(() => {
    void api.tour(b.id, 24, pace).then(setTour).catch(() => setTour(null));
  }, [b.id, b.revision, pace]);

  const busy = jobs.some((j) => !TERMINAL.includes(j.status));
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(() => void refresh(), 1500);
    return () => clearInterval(t);
  }, [busy, refresh]);

  const [boardVary, setBoardVary] = useState("facades");
  const start = async (req: Record<string, unknown>) => {
    try {
      const j = await api.render(b.id, req);
      await refresh();
      return j;
    } catch (e) {
      notify(e instanceof Error ? e.message : String(e), "error");
      return null;
    }
  };

  const renderStills = async () => {
    const [w, h] = RES["1080p"];
    for (const id of picked) {
      await start({ kind: "still", engine: stillEngine, camera_id: id, width: w, height: h });
    }
  };

  const recordQuick = async () => {
    const [w, h] = RES[quickRes];
    const t = await api.tour(b.id, 30, pace).catch(() => null);
    if (!t || !t.frames.length) return notify("There are no rooms to walk through yet.", "error");
    const job = await start({ kind: "capture", width: w, height: h, fps: 30, pace, title: `Walkthrough · ${quickRes} · quick` });
    if (job) setCapture({ job, tour: t, w, h });
  };

  const recordHQ = async () => {
    const [w, h] = RES[hqRes];
    await start({ kind: "video", engine: "eevee", width: w, height: h, samples: 16, fps: 24, pace, title: `Walkthrough · ${hqRes} · Blender Eevee` });
  };

  const stillEst = useMemo(
    () => estimate(stillEngine, 1920, 1080, 64, 1, score) * picked.length,
    [stillEngine, picked.length, score],
  );
  const hqEst = tour ? estimate("eevee", RES[hqRes][0], RES[hqRes][1], 16, tour.frames.length, score) : null;
  const noRooms = !b.rooms.length;

  return (
    <div className="studio">
      <div className="studio-head">
        <div>
          <h2>Render studio</h2>
          <p className="muted">
            Uses this project's furniture, finishes and <b>{b.finishes.lighting === "night" ? "night" : b.finishes.lighting === "golden" ? "golden-hour" : "daylight"}</b> lighting
            (change them in the Design tab). Everything renders on this computer.
          </p>
        </div>
        <button className="btn" onClick={() => void saveFile("package")} disabled={!b.walls.length}
          title="A zip with an offline 3D viewer, the newest video, your stills and the room schedule">
          <Icon name="box" size={15} /> Client package (.zip)
        </button>
      </div>

      {noRooms && <div className="studio-note">Close the walls into rooms first: the walkthrough and room views need rooms.</div>}
      {!b.furniture.length && !noRooms && (
        <div className="studio-note">
          The house has no furniture yet. Use <b>Design › Furnish all rooms</b> for a more realistic walkthrough.
        </div>
      )}

      <section className="studio-grid">
        <div className="card">
          <div className="card-head"><Icon name="film" /> <h3>Quick walkthrough video</h3></div>
          <p className="muted">Recorded from the app's own 3D view. Fast on any computer; looks like the Walk view.</p>
          <div className="row-opts">
            <Seg value={quickRes} options={["720p", "1080p"]} onChange={(v) => setQuickRes(v as Res)} />
            <Seg value={pace} options={["short", "standard", "slow"]} onChange={setPace} />
          </div>
          <div className="est">{tour ? <>{fmtDuration(tour.duration)} video · ready in about {fmtDuration(tour.frames.length / 24 * 1.4 + 10)}</> : "…"}</div>
          <button className="btn primary" disabled={noRooms || !!capture} onClick={() => void recordQuick()}>
            <Icon name="play" size={14} /> Record
          </button>
        </div>

        <div className="card">
          <div className="card-head"><Icon name="film" /> <h3>HQ walkthrough video</h3></div>
          <p className="muted">Rendered in Blender Eevee with soft shadows and reflections. Runs in the background; you can keep working.</p>
          <div className="row-opts">
            <Seg value={hqRes} options={["720p", "1080p"]} onChange={(v) => setHqRes(v as Res)} />
          </div>
          <div className="est">
            {!blender ? "Needs Blender 4.2+ (blender.org)" : hqEst ? <>about {fmtDuration(hqEst)} on this computer</> : "…"}
            {blender && hqEst && hqEst > 3600 && <span className="warn-text"> · long: plug in your charger</span>}
          </div>
          <button className="btn" disabled={noRooms || !blender} onClick={() => void recordHQ()}>
            <Icon name="film" size={14} /> Render in Blender
          </button>
        </div>

        <div className="card wide">
          <div className="card-head"><Icon name="sparkle" /> <h3>Design board</h3></div>
          <p className="muted">
            One Blender run in the background renders the same front view in every outside style, every lighting mood, or
            every interior style, and puts them side by side: a quick way to let the client choose.
          </p>
          <div className="row-opts">
            <Seg value={boardVary} options={["facades", "lighting", "styles"]}
              labels={{ facades: "Outside styles", lighting: "Lighting", styles: "Interior styles" }} onChange={setBoardVary} />
            <span className="est">{!blender ? "Needs Blender 4.2+" : `about ${fmtDuration(estimate("cycles", 960, 600, 32, boardVary === "facades" ? 5 : boardVary === "lighting" ? 3 : 4, score) + 60)}`}</span>
          </div>
          <button className="btn" disabled={!blender || noRooms}
            onClick={() => void start({ kind: "board", vary: boardVary, engine: "cycles", width: 960, height: 600, samples: 32,
              title: `Design board · ${{ facades: "outside styles", lighting: "lighting", styles: "interior styles" }[boardVary]}` })}>
            <Icon name="sparkle" size={14} /> Render board
          </button>
        </div>

        <div className="card wide">
          <div className="card-head"><Icon name="camera" /> <h3>Still images</h3></div>
          <div className="chips">
            {cams.map((c) => (
              <button key={c.id} className={`chip ${picked.includes(c.id) ? "on" : ""}`}
                onClick={() => setPicked((p) => (p.includes(c.id) ? p.filter((x) => x !== c.id) : [...p, c.id]))}>
                {c.title}
              </button>
            ))}
          </div>
          <div className="row-opts">
            <Seg value={stillEngine} options={["cycles", "eevee"]} labels={{ eevee: "Quick preview", cycles: "Realistic" }}
              onChange={(v) => setStillEngine(v as "eevee" | "cycles")} />
            <span className="est">1920×1080 · about {fmtDuration(stillEst)}{!blender ? " · needs Blender" : ""}</span>
          </div>
          <button className="btn" disabled={!picked.length || !blender || !b.walls.length} onClick={() => void renderStills()}>
            <Icon name="camera" size={14} /> Render {picked.length || ""} {picked.length === 1 ? "image" : "images"}
          </button>
        </div>
      </section>

      <section>
        <h3 className="studio-sub">Results</h3>
        {!jobs.length && <p className="muted">Nothing rendered yet.</p>}
        <div className="results">
          {jobs.map((j) => (
            <JobCard key={j.id} b={b} j={j} onChange={refresh} />
          ))}
        </div>
      </section>

      {capture && (
        <CaptureOverlay b={b} {...capture} onClose={() => { setCapture(null); void refresh(); }} />
      )}
    </div>
  );
}

function Seg({ value, options, labels, onChange }: { value: string; options: string[]; labels?: Record<string, string>; onChange: (v: string) => void }) {
  return (
    <div className="seg">
      {options.map((o) => (
        <button key={o} className={value === o ? "on" : ""} onClick={() => onChange(o)}>{labels?.[o] ?? o[0].toUpperCase() + o.slice(1)}</button>
      ))}
    </div>
  );
}

function JobCard({ b, j, onChange }: { b: Building; j: RenderJob; onChange: () => void }) {
  const { notify, saveFile } = useStore();
  const running = !TERMINAL.includes(j.status);
  const out = j.outputs[0];
  const act = async (fn: () => Promise<unknown>) => {
    try {
      await fn();
    } catch (e) {
      notify(e instanceof Error ? e.message : String(e), "error");
    }
    onChange();
  };
  const label: Record<string, string> = {
    receiving: "Recording", queued: "Waiting", running: "Rendering", encoding: "Making MP4", done: "Done", failed: "Failed", cancelled: "Cancelled",
  };
  return (
    <div className={`job ${j.status}`}>
      <div className="job-media">
        {j.status === "done" && out?.type === "video" ? (
          <video src={api.renderFileUrl(b.id, j, out.name)} controls preload="metadata"
            poster={j.thumb ? api.renderFileUrl(b.id, j, j.thumb) : undefined} />
        ) : j.status === "done" && out?.type === "image" ? (
          <a href={api.renderFileUrl(b.id, j, out.name)} target="_blank" rel="noreferrer">
            <img src={api.renderFileUrl(b.id, j, out.name)} alt={j.title} />
          </a>
        ) : (
          <div className="job-placeholder">
            <Icon name={j.kind === "still" ? "camera" : j.kind === "board" ? "sparkle" : "film"} size={28} />
          </div>
        )}
      </div>
      <div className="job-info">
        <div className="job-title">{j.title}</div>
        <div className="faint mono" style={{ fontSize: 11.5 }}>
          {j.width}×{j.height} · {j.engine === "browser" ? "app 3D view" : j.engine === "cycles" ? "Cycles" : "Eevee"}
          {j.kind === "board" ? ` · ${j.frames_total} views` : j.kind !== "still" ? ` · ${Math.round(j.frames_total / j.fps)} s` : ""} · {j.lighting}
          {out?.size_mb ? ` · ${out.size_mb} MB` : ""}
        </div>
        {running && (
          <>
            <div className="bar"><span style={{ width: `${Math.round(j.progress * 100)}%` }} /></div>
            <div className="faint" style={{ fontSize: 12 }}>
              {label[j.status]} {Math.round(j.progress * 100)}%
              {j.eta_s != null && j.status === "running" ? ` · about ${fmtDuration(j.eta_s)} left` : j.status === "queued" ? ` · estimated ${fmtDuration(j.estimate_s)}` : ""}
            </div>
          </>
        )}
        {j.status === "failed" && <div className="err-text">{j.error}</div>}
        {j.status === "done" && j.finished && j.started && (
          <div className="faint" style={{ fontSize: 12 }}>Took {fmtDuration(j.finished - j.started)}</div>
        )}
        <div className="job-actions">
          {running && j.status !== "receiving" && (
            <button className="btn sm" onClick={() => void act(() => api.cancelRender(b.id, j.id))}>Cancel</button>
          )}
          {j.status === "done" && (
            <button className="btn sm" onClick={() => void saveFile("render", j.id)}>
              <Icon name="download" size={13} /> Save
            </button>
          )}
          {!running && (
            <button className="btn sm ghost" onClick={() => void act(() => api.deleteRender(b.id, j.id))}>Delete</button>
          )}
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- browser capture

function CaptureOverlay({ b, job, tour, w, h, onClose }: { b: Building; job: RenderJob; tour: Tour; w: number; h: number; onClose: () => void }) {
  const [ready, setReady] = useState(false);
  const [done, setDone] = useState(0);
  const [phase, setPhase] = useState<"loading" | "recording" | "sending" | "error">("loading");
  const cancelled = useRef(false);
  const onReady = useCallback(() => setReady(true), []);

  const cancel = async () => {
    cancelled.current = true;
    await api.cancelRender(b.id, job.id).catch(() => undefined);
    onClose();
  };

  return (
    <div className="modal-back">
      <div className="modal capture">
        <h3>Recording the walkthrough</h3>
        <div className="capture-view" style={{ aspectRatio: `${w} / ${h}` }}>
          <Canvas frameloop="never" dpr={1} gl={{ antialias: true, preserveDrawingBuffer: true }}
            camera={{ fov: 75, near: 0.05, far: 500 }}
            onCreated={({ gl }) => {
              gl.toneMapping = THREE.NeutralToneMapping;
            }}>
            <SceneLights b={b} walk shadows mapSize={2048} />
            <Suspense fallback={null}>
              <Model b={b} walk shadows interactive={false} onReady={onReady} />
            </Suspense>
            {ready && (
              <Recorder b={b} job={job} tour={tour} w={w} h={h} cancelled={cancelled}
                onProgress={(n) => { setPhase("recording"); setDone(n); }}
                onPhase={setPhase} onFinish={onClose} />
            )}
          </Canvas>
        </div>
        <div className="bar"><span style={{ width: `${Math.round((done / tour.frames.length) * 100)}%` }} /></div>
        <div className="panel-head">
          <span className="muted" style={{ fontSize: 13 }}>
            {phase === "loading" ? "Loading the house…" : phase === "sending" ? "Making the MP4…" : `Frame ${done} of ${tour.frames.length}`}
          </span>
          <button className="btn sm" onClick={() => void cancel()}>Cancel</button>
        </div>
      </div>
    </div>
  );
}

function Recorder({ b, job, tour, w, h, cancelled, onProgress, onPhase, onFinish }: {
  b: Building; job: RenderJob; tour: Tour; w: number; h: number; cancelled: React.MutableRefObject<boolean>;
  onProgress: (n: number) => void; onPhase: (p: "sending" | "error") => void; onFinish: () => void;
}) {
  const { gl, scene, camera } = useThree();
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const cam = camera as THREE.PerspectiveCamera;
    const run = async () => {
      gl.setPixelRatio(1);
      gl.setSize(w, h, false);
      cam.aspect = w / h;
      cam.updateProjectionMatrix();
      const canvas = gl.domElement;
      const BATCH = 12;
      let batch: Blob[] = [];
      let batchStart = 0;
      for (let i = 0; i < tour.frames.length; i++) {
        if (cancelled.current) return;
        applyFrame(cam, tour.frames[i]);
        gl.render(scene, cam);
        const blob = await new Promise<Blob | null>((res) => canvas.toBlob(res, "image/jpeg", 0.9));
        if (!blob) throw new Error("couldn't read a frame from the 3D view");
        batch.push(blob);
        if (batch.length === BATCH || i === tour.frames.length - 1) {
          await api.sendFrames(b.id, job.id, batchStart, batch);
          batchStart = i + 1;
          batch = [];
          onProgress(i + 1);
        }
      }
      onPhase("sending");
      await api.finishCapture(b.id, job.id);
      onFinish();
    };
    run().catch((e) => {
      onPhase("error");
      useStore.getState().notify(`Recording failed: ${e instanceof Error ? e.message : e}`, "error");
      void api.cancelRender(b.id, job.id).catch(() => undefined);
      onFinish();
    });
  }, [gl, scene, camera, b.id, job.id, tour, w, h, cancelled, onProgress, onPhase, onFinish]);
  return null;
}
