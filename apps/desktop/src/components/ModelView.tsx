// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import { OrbitControls, Sky, useGLTF } from "@react-three/drei";
import { Canvas, type ThreeEvent, useFrame, useThree } from "@react-three/fiber";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { api } from "../lib/api";
import { levelIndex, levelView, polygonCentroid, sortedLevels } from "../lib/geom";
import { useStore } from "../lib/store";
import { Icon } from "./Icon";
import type { Building, Room, Tour } from "../lib/types";

const EYE = 1.6;
const SPEED = 1.8; // m/s
const RADIUS = 0.28; // how close you can get to a wall
const ACCENT = new THREE.Color("#ff5a1f");

/** node name "wall__w3__0" / "door__o7__leaf" / "floor__r2" → element id */
function elementId(name: string): string | null {
  const parts = name.split("__");
  return parts.length >= 2 ? parts[1] : null;
}

const roomCenter = (r: Room, base = 0): THREE.Vector3 => {
  const c = polygonCentroid(r.polygon);
  return new THREE.Vector3(c[0] / 1000, base + EYE, -c[1] / 1000);
};

/** Viewer lighting for each preset; matches the Blender presets in assets/materials.py. */
export const LIGHT_PRESETS = {
  day: { bgOrbit: "#f6f3ee", bgWalk: "#dfe8ee", hemi: ["#ffffff", "#b5a892", 0.75], sun: ["#fff1de", 2.2, [-12, 18, 10]], ambient: 0.08, lamps: 0 },
  golden: { bgOrbit: "#f4e3cf", bgWalk: "#f0d2b4", hemi: ["#ffe2c2", "#a88f74", 0.75], sun: ["#ffb26b", 1.8, [-22, 6, 6]], ambient: 0.18, lamps: 0.5 },
  night: { bgOrbit: "#1d2431", bgWalk: "#141a24", hemi: ["#5a6a8a", "#1a1a22", 0.22], sun: ["#9fb4ff", 0.15, [10, 20, -8]], ambient: 0.06, lamps: 1 },
} as const;

/** Sky, sun and one warm lamp per room (at night and golden hour). */
export function SceneLights({ b, walk, shadows, mapSize, sky = walk }: { b: Building; walk: boolean; shadows: boolean; mapSize: number; sky?: boolean }) {
  const L = LIGHT_PRESETS[(b.finishes?.lighting as keyof typeof LIGHT_PRESETS) ?? "day"] ?? LIGHT_PRESETS.day;
  const ceil = Math.min(...b.walls.map((w) => w.height), b.settings.wall_height) / 1000;
  const elev = new Map((b.levels ?? []).map((l) => [l.id, l.elevation / 1000]));
  const { gl, scene } = useThree();
  // Offline reflections (no HDRI download): metal, glass and glossy tiles look real.
  useEffect(() => {
    const pmrem = new THREE.PMREMGenerator(gl);
    const env = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    scene.environment = env;
    scene.environmentIntensity = L.lamps >= 1 ? 0.12 : 0.45;
    return () => {
      scene.environment = null;
      env.dispose();
      pmrem.dispose();
    };
  }, [gl, scene, L.lamps]);
  return (
    <>
      <color attach="background" args={[walk ? L.bgWalk : L.bgOrbit]} />
      {sky && L.lamps < 1 && (
        <Sky distance={400} sunPosition={L.sun[2] as unknown as [number, number, number]} turbidity={L.lamps > 0 ? 8 : 3}
          rayleigh={L.lamps > 0 ? 2 : 0.6} mieCoefficient={0.004} mieDirectionalG={0.8} />
      )}
      <hemisphereLight args={[L.hemi[0], L.hemi[1], L.hemi[2]]} />
      <ambientLight intensity={L.ambient} />
      <directionalLight
        position={L.sun[2] as unknown as [number, number, number]}
        color={L.sun[0]}
        intensity={L.sun[1]}
        castShadow={shadows}
        shadow-mapSize-width={mapSize || 1024}
        shadow-mapSize-height={mapSize || 1024}
        shadow-camera-left={-25}
        shadow-camera-right={25}
        shadow-camera-top={25}
        shadow-camera-bottom={-25}
        shadow-bias={-0.0004}
      />
      {L.lamps > 0 &&
        b.rooms.map((r) => {
          const c = roomCenter(r);
          return <pointLight key={r.id} position={[c.x, (elev.get(r.level) ?? 0) + ceil - 0.35, c.z]} color="#ffd29a" intensity={(4 + r.area_m2 * 0.9) * L.lamps} decay={2} />;
        })}
      {walk && L.lamps === 0 && <pointLight position={[5, 2.6, -4]} intensity={6} distance={14} />}
    </>
  );
}

export default function ModelView({ walk }: { walk: boolean }) {
  const { building, profile, level } = useStore();
  const viewer = profile?.settings.viewer;
  const b = building!;
  const base = (sortedLevels(b).find((l) => l.id === level)?.elevation ?? 0) / 1000;
  const floorRooms = useMemo(() => levelView(b, level).rooms, [b, level]);
  const startRoom = useMemo(() => [...floorRooms].sort((x, y) => y.area_m2 - x.area_m2)[0], [floorRooms]);
  const teleport = useRef<((r: Room) => void) | null>(null);
  const [tour, setTour] = useState<Tour | null>(null);
  const [chapter, setChapter] = useState<string | null>(null);
  const [outside, setOutside] = useState(false); // whole house with its roof, instead of the cut-away
  const playTour = async () => {
    try {
      setTour(await api.tour(b.id, 30));
    } catch (e) {
      useStore.getState().notify(e instanceof Error ? e.message : String(e), "error");
    }
  };

  return (
    <>
      <Canvas
        key={walk ? "walk" : "orbit"}
        shadows={viewer?.shadows ? "soft" : false}
        dpr={[1, viewer?.max_pixel_ratio ?? 1.5]}
        gl={{ antialias: viewer?.antialias ?? true, preserveDrawingBuffer: true }}
        camera={{ fov: walk ? 70 : 45, near: 0.05, far: 500, position: [8, 14, 16] }}
        onCreated={({ gl }) => {
          gl.toneMapping = THREE.NeutralToneMapping;
          gl.toneMappingExposure = 1.0;
        }}
      >
        <SceneLights b={b} walk={walk} shadows={!!viewer?.shadows} mapSize={viewer?.shadow_map_size ?? 1024} sky={walk || outside} />
        <mesh rotation-x={-Math.PI / 2} position-y={b.finishes.landscape && b.site ? -0.6 : -0.16} receiveShadow>
          <circleGeometry args={[80, 64]} />
          <meshStandardMaterial color={walk || outside ? "#66724a" : "#e6e0d3"} roughness={1} />
        </mesh>
        <Suspense fallback={null}>
          <Model b={b} walk={walk} shadows={!!viewer?.shadows} outside={outside} />
        </Suspense>
        {walk && tour ? (
          <TourPlayer tour={tour} onChapter={setChapter} onEnd={() => { setTour(null); setChapter(null); }} />
        ) : walk ? (
          <WalkControls start={startRoom ? roomCenter(startRoom, base) : new THREE.Vector3(2, base + EYE, -2)} base={base}
            teleportRef={teleport} />
        ) : (
          <OrbitRig b={b} />
        )}
      </Canvas>
      {walk ? (
        <>
          <div className="rooms-jump">
            {tour ? (
              <>
                <span className="tour-chip">{chapter ?? "Tour"}</span>
                <button className="btn sm dark" onClick={() => { setTour(null); setChapter(null); }}>
                  <Icon name="stop" size={13} /> Stop
                </button>
              </>
            ) : (
              <button className="btn sm dark" onClick={() => void playTour()} disabled={!b.rooms.length}>
                <Icon name="play" size={13} /> Play tour
              </button>
            )}
            {!tour && floorRooms.map((r) => (
              <button key={r.id} className="btn sm" onClick={() => teleport.current?.(r)}>
                {r.name}
              </button>
            ))}
          </div>
          <div className="walk-help">
            <span><span className="kbd">W</span> <span className="kbd">S</span> walk</span>
            <span><span className="kbd">A</span> <span className="kbd">D</span> step</span>
            <span><span className="kbd">←</span> <span className="kbd">→</span> turn</span>
            <span>drag to look</span>
          </div>
        </>
      ) : (
        <>
          <div className="rooms-jump">
            <button className={`btn sm ${outside ? "dark" : ""}`} onClick={() => setOutside(!outside)}
              title="Show the whole house with its roof, or cut it open to see inside">
              <Icon name="roof" size={13} /> {outside ? "Outside view" : "Cut-away"}
            </button>
          </div>
          <div className="hud">Drag to orbit · right-drag to pan · scroll to zoom · click a part to inspect it</div>
        </>
      )}
    </>
  );
}

export function Model({ b, walk, shadows, onReady, interactive = true, outside = false }: {
  b: Building; walk: boolean; shadows: boolean; onReady?: () => void; interactive?: boolean; outside?: boolean;
}) {
  const url = api.glbUrl(b);
  const gltf = useGLTF(url, false);
  const { selection, select, level } = useStore();
  const scene = useMemo(() => gltf.scene.clone(true), [gltf]);
  const lvIndex = useMemo(() => levelIndex(b), [b]);
  const elev = useMemo(() => new Map(sortedLevels(b).map((l) => [l.id, l.elevation])), [b]);

  useEffect(() => () => useGLTF.clear(url), [url]);

  // One-time material setup per loaded scene.
  useEffect(() => {
    scene.traverse((o) => {
      const m = o as THREE.Mesh;
      if (!m.isMesh) return;
      const mat = (m.material as THREE.MeshStandardMaterial).clone();
      if (mat.transparent) mat.depthWrite = false;
      m.material = mat;
      m.userData.baseEmissive = mat.emissive.clone();
      const n = m.name || m.parent?.name || "";
      m.userData.id = elementId(n);
      m.userData.kind = n.split("__")[0];
      m.castShadow = shadows && !n.startsWith("floor") && !n.startsWith("ceiling");
      m.receiveShadow = shadows;
    });
    onReady?.();
  }, [scene, shadows, onReady]);

  // Ceilings and roofs only when you're inside; floors above the one you're on are lifted off
  // (cut-away); highlight the selection.
  useEffect(() => {
    const top = elev.get(level) ?? 0;
    scene.traverse((o) => {
      const m = o as THREE.Mesh;
      if (!m.isMesh) return;
      const lv = lvIndex.get(m.userData.id as string);
      const above = lv !== undefined && (elev.get(lv) ?? 0) > top;
      const kind = m.userData.kind;
      m.visible = outside || (!(above && !walk) && !((kind === "ceiling" || kind === "roof") && !walk));
      const mat = m.material as THREE.MeshStandardMaterial;
      const on = !walk && selection && m.userData.id === selection;
      mat.emissive.copy(on ? ACCENT : m.userData.baseEmissive);
      mat.emissiveIntensity = on ? 0.45 : 1;
    });
  }, [scene, selection, walk, level, lvIndex, elev, outside]);

  const onClick = (e: ThreeEvent<MouseEvent>) => {
    if (walk || e.delta > 4) return; // ignore orbit drags
    e.stopPropagation();
    select((e.object.userData.id as string | null) ?? null);
  };

  if (!interactive) return <primitive object={scene} />;
  return <primitive object={scene} onClick={onClick} onPointerMissed={() => !walk && select(null)} />;
}

function OrbitRig({ b }: { b: Building }) {
  const { camera } = useThree();
  const center = useMemo(() => {
    const pts = b.walls.flatMap((w) => [w.start, w.end]);
    if (!pts.length) return new THREE.Vector3(0, 1, 0);
    const xs = pts.map((p) => p[0] / 1000);
    const ys = pts.map((p) => p[1] / 1000);
    return new THREE.Vector3((Math.min(...xs) + Math.max(...xs)) / 2, 1, -(Math.min(...ys) + Math.max(...ys)) / 2);
  }, [b.walls]);
  const size = useMemo(() => {
    const pts = b.walls.flatMap((w) => [w.start, w.end]);
    if (!pts.length) return 10;
    const xs = pts.map((p) => p[0] / 1000);
    const ys = pts.map((p) => p[1] / 1000);
    return Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys), 4);
  }, [b.walls]);
  const placed = useRef(false);
  useEffect(() => {
    if (placed.current) return;
    placed.current = true;
    camera.position.set(center.x + size * 1.0, size * 1.35, center.z + size * 1.45);
    camera.lookAt(center);
  }, [camera, center, size]);
  return <OrbitControls target={center} makeDefault maxPolarAngle={Math.PI / 2.05} minDistance={2} maxDistance={size * 6} enableDamping />;
}

function WalkControls({ start, base, teleportRef }: {
  start: THREE.Vector3; base: number; teleportRef: React.MutableRefObject<((r: Room) => void) | null>;
}) {
  const { camera, gl, scene } = useThree();
  const keys = useRef(new Set<string>());
  const yaw = useRef(0);
  const pitch = useRef(0);
  const ray = useMemo(() => new THREE.Raycaster(), []);
  const colliders = useRef<THREE.Object3D[]>([]);

  useEffect(() => {
    camera.position.copy(start);
    yaw.current = 0;
    pitch.current = 0;
    teleportRef.current = (r: Room) => camera.position.copy(roomCenter(r, base));
    return () => {
      teleportRef.current = null;
    };
  }, [camera, start, base, teleportRef]);

  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).tagName === "INPUT") return;
      keys.current.add(e.key.toLowerCase());
      if (["arrowup", "arrowdown", "arrowleft", "arrowright", " "].includes(e.key.toLowerCase())) e.preventDefault();
    };
    const up = (e: KeyboardEvent) => keys.current.delete(e.key.toLowerCase());
    const blur = () => keys.current.clear();
    let dragging = false;
    let last: [number, number] = [0, 0];
    const el = gl.domElement;
    const pd = (e: PointerEvent) => {
      dragging = true;
      last = [e.clientX, e.clientY];
      el.setPointerCapture(e.pointerId);
    };
    const pm = (e: PointerEvent) => {
      if (!dragging) return;
      yaw.current -= (e.clientX - last[0]) * 0.004;
      pitch.current = Math.max(-1.2, Math.min(1.2, pitch.current - (e.clientY - last[1]) * 0.004));
      last = [e.clientX, e.clientY];
    };
    const pu = () => (dragging = false);
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", blur);
    el.addEventListener("pointerdown", pd);
    el.addEventListener("pointermove", pm);
    el.addEventListener("pointerup", pu);
    el.style.cursor = "grab";
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
      window.removeEventListener("blur", blur);
      el.removeEventListener("pointerdown", pd);
      el.removeEventListener("pointermove", pm);
      el.removeEventListener("pointerup", pu);
    };
  }, [gl]);

  const blocked = (from: THREE.Vector3, dir: THREE.Vector3, step: number) => {
    if (!colliders.current.length) {
      scene.traverse((o) => {
        const k = o.userData.kind;
        if ((o as THREE.Mesh).isMesh && (k === "wall" || k === "door" || k === "window" || k === "furn" || k === "stair")) colliders.current.push(o);
      });
    }
    for (const h of [0.4, 1.1]) {
      ray.set(new THREE.Vector3(from.x, base + h, from.z), dir);
      ray.far = step + RADIUS;
      if (ray.intersectObjects(colliders.current, false).length) return true;
    }
    return false;
  };

  useFrame((_, dt) => {
    const k = keys.current;
    dt = Math.min(dt, 0.05);
    if (k.has("arrowleft")) yaw.current += 1.8 * dt;
    if (k.has("arrowright")) yaw.current -= 1.8 * dt;
    const fwd = (k.has("w") || k.has("arrowup") ? 1 : 0) - (k.has("s") || k.has("arrowdown") ? 1 : 0);
    const side = (k.has("d") ? 1 : 0) - (k.has("a") ? 1 : 0);
    const forward = new THREE.Vector3(-Math.sin(yaw.current), 0, -Math.cos(yaw.current));
    const right = new THREE.Vector3(Math.cos(yaw.current), 0, -Math.sin(yaw.current));
    const move = forward.multiplyScalar(fwd).add(right.multiplyScalar(side));
    if (move.lengthSq() > 0) {
      move.normalize().multiplyScalar(SPEED * dt);
      // Slide along walls: try each axis on its own.
      for (const axis of [new THREE.Vector3(move.x, 0, 0), new THREE.Vector3(0, 0, move.z)]) {
        const len = axis.length();
        if (len < 1e-6) continue;
        if (!blocked(camera.position, axis.clone().normalize(), len)) camera.position.add(axis);
      }
    }
    camera.position.y = base + EYE;
    camera.rotation.set(pitch.current, yaw.current, 0, "YXZ");
  });
  return null;
}

/** Plays the planned walkthrough: the same route the video uses. */
export function TourPlayer({ tour, onChapter, onEnd }: { tour: Tour; onChapter?: (t: string) => void; onEnd?: () => void }) {
  const { camera } = useThree();
  const t = useRef(0);
  const lastCh = useRef<string | null>(null);
  useEffect(() => {
    t.current = 0;
    const stop = (e: KeyboardEvent) => e.key === "Escape" && onEnd?.();
    window.addEventListener("keydown", stop);
    return () => window.removeEventListener("keydown", stop);
  }, [tour, onEnd]);
  useFrame((_, dt) => {
    t.current += Math.min(dt, 0.1);
    const i = Math.floor(t.current * tour.fps);
    if (i >= tour.frames.length) {
      onEnd?.();
      return;
    }
    applyFrame(camera, tour.frames[i]);
    const ch = [...tour.chapters].reverse().find((c) => c.frame <= i);
    if (ch && ch.title !== lastCh.current) {
      lastCh.current = ch.title;
      onChapter?.(ch.title);
    }
  });
  return null;
}

export function applyFrame(camera: THREE.Camera, f: readonly number[]) {
  camera.position.set(f[0], f[1], f[2]);
  camera.up.set(0, 1, 0);
  camera.lookAt(f[3], f[4], f[5]);
}
