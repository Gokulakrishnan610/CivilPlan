// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
// Offline viewer embedded in the client package (index.html). Built into a single
// IIFE by `npm run build:client-viewer` and inlined by engine/render/package.py.
// No network: the GLB arrives base64-encoded in <script id="cp-data">.
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";

type Frame = [number, number, number, number, number, number];
interface Data {
  glb: string;
  tour: { fps: number; frames: Frame[]; chapters: { frame: number; title: string }[] };
  lighting: "day" | "golden" | "night";
}

const data: Data = JSON.parse(document.getElementById("cp-data")!.textContent!);
const host = document.getElementById("viewer")!;
const bar = document.getElementById("bar")!;
const help = document.getElementById("help")!;

const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.toneMapping = THREE.NeutralToneMapping;
renderer.shadowMap.enabled = true;
host.prepend(renderer.domElement);

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(50, 1, 0.05, 500);
const LIGHT = {
  day: { bg: "#eef0ee", sun: ["#fff6ea", 1.6], hemi: 1.2, lamps: 0 },
  golden: { bg: "#f3dcc4", sun: ["#ffb26b", 1.7], hemi: 0.75, lamps: 0.5 },
  night: { bg: "#18202c", sun: ["#9fb4ff", 0.15], hemi: 0.2, lamps: 1 },
}[data.lighting] ?? { bg: "#eef0ee", sun: ["#fff6ea", 1.6], hemi: 1.2, lamps: 0 };
scene.background = new THREE.Color(LIGHT.bg);
scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
scene.environmentIntensity = LIGHT.lamps >= 1 ? 0.12 : 0.45;
scene.add(new THREE.HemisphereLight("#ffffff", "#c9bfae", LIGHT.hemi as number));
const sun = new THREE.DirectionalLight(LIGHT.sun[0] as string, LIGHT.sun[1] as number);
sun.position.set(-12, 18, 10);
sun.castShadow = true;
sun.shadow.mapSize.set(2048, 2048);
Object.assign(sun.shadow.camera, { left: -25, right: 25, top: 25, bottom: -25 });
scene.add(sun);

const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.maxPolarAngle = Math.PI / 2.05;

let model: THREE.Object3D | null = null;
const colliders: THREE.Object3D[] = [];
const ceilings: THREE.Object3D[] = [];
const box = new THREE.Box3();

const bytes = Uint8Array.from(atob(data.glb), (c) => c.charCodeAt(0));
new GLTFLoader().parse(bytes.buffer, "", (gltf) => {
  model = gltf.scene;
  model.traverse((o) => {
    const m = o as THREE.Mesh;
    if (!m.isMesh) return;
    const kind = (m.name || m.parent?.name || "").split("__")[0];
    m.castShadow = kind !== "floor" && kind !== "ceiling";
    m.receiveShadow = true;
    if (kind === "ceiling") ceilings.push(m);
    if (["wall", "door", "window", "furn"].includes(kind)) colliders.push(m);
    const mat = m.material as THREE.MeshStandardMaterial;
    if (mat.transparent) mat.depthWrite = false;
  });
  scene.add(model);
  box.setFromObject(model);
  if (LIGHT.lamps) {
    for (const c of ceilings) {
      const b = new THREE.Box3().setFromObject(c);
      const p = b.getCenter(new THREE.Vector3());
      const l = new THREE.PointLight("#ffd29a", (6 + (b.max.x - b.min.x) * (b.max.z - b.min.z)) * LIGHT.lamps, 0, 2);
      l.position.set(p.x, b.min.y - 0.35, p.z);
      scene.add(l);
    }
  }
  setMode("orbit");
});

// ---- modes --------------------------------------------------------------------
type Mode = "orbit" | "walk" | "tour";
let mode: Mode = "orbit";
const buttons: Record<string, HTMLButtonElement> = {};
for (const [id, label] of [["orbit", "Overview"], ["walk", "Walk"], ["tour", "Play tour"]] as const) {
  const b = document.createElement("button");
  b.textContent = label;
  b.onclick = () => setMode(id);
  bar.appendChild(b);
  buttons[id] = b;
}

function setMode(m: Mode) {
  mode = m;
  Object.entries(buttons).forEach(([k, b]) => b.classList.toggle("on", k === m));
  ceilings.forEach((c) => (c.visible = m !== "orbit"));
  controls.enabled = m === "orbit";
  camera.fov = m === "orbit" ? 45 : 72;
  camera.updateProjectionMatrix();
  if (m === "orbit") {
    const c = box.getCenter(new THREE.Vector3());
    const s = box.getSize(new THREE.Vector3());
    const size = Math.max(s.x, s.z, 4);
    camera.position.set(c.x + size, size * 1.3, c.z + size * 1.4);
    controls.target.copy(c);
    help.textContent = "Drag to turn · right-drag to pan · scroll to zoom";
  } else if (m === "walk") {
    const f = data.tour.frames[Math.min(data.tour.frames.length - 1, data.tour.chapters[1]?.frame ?? 0)];
    if (f) camera.position.set(f[0], 1.6, f[2]);
    yaw = 0;
    pitch = 0;
    help.textContent = "W A S D to walk · drag to look · arrow keys to turn";
  } else {
    tourT = 0;
    help.textContent = "Playing the tour…";
  }
}

// ---- walk ------------------------------------------------------------------------
const keys = new Set<string>();
let yaw = 0;
let pitch = 0;
let dragging = false;
let last: [number, number] = [0, 0];
window.addEventListener("keydown", (e) => {
  if (mode !== "orbit") {
    keys.add(e.key.toLowerCase());
    if (e.key.startsWith("Arrow") || e.key === " ") e.preventDefault();
  }
});
window.addEventListener("keyup", (e) => keys.delete(e.key.toLowerCase()));
renderer.domElement.addEventListener("pointerdown", (e) => {
  if (mode === "tour") setMode("walk");
  dragging = true;
  last = [e.clientX, e.clientY];
});
window.addEventListener("pointerup", () => (dragging = false));
window.addEventListener("pointermove", (e) => {
  if (!dragging || mode !== "walk") return;
  yaw -= (e.clientX - last[0]) * 0.004;
  pitch = Math.max(-1.2, Math.min(1.2, pitch - (e.clientY - last[1]) * 0.004));
  last = [e.clientX, e.clientY];
});
const ray = new THREE.Raycaster();
function blocked(from: THREE.Vector3, dir: THREE.Vector3, step: number) {
  for (const h of [0.4, 1.1]) {
    ray.set(new THREE.Vector3(from.x, h, from.z), dir);
    ray.far = step + 0.28;
    if (ray.intersectObjects(colliders, false).length) return true;
  }
  return false;
}

// ---- loop -------------------------------------------------------------------------
let tourT = 0;
const clock = new THREE.Clock();
function resize() {
  const w = host.clientWidth;
  const h = host.clientHeight;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
new ResizeObserver(resize).observe(host);
resize();

renderer.setAnimationLoop(() => {
  const dt = Math.min(clock.getDelta(), 0.05);
  if (mode === "orbit") controls.update();
  else if (mode === "tour") {
    tourT += dt;
    const i = Math.floor(tourT * data.tour.fps);
    const f = data.tour.frames[i];
    if (!f) setMode("orbit");
    else {
      camera.position.set(f[0], f[1], f[2]);
      camera.lookAt(f[3], f[4], f[5]);
      const ch = [...data.tour.chapters].reverse().find((c) => c.frame <= i);
      if (ch) help.textContent = ch.title;
    }
  } else {
    if (keys.has("arrowleft")) yaw += 1.8 * dt;
    if (keys.has("arrowright")) yaw -= 1.8 * dt;
    const fwd = (keys.has("w") || keys.has("arrowup") ? 1 : 0) - (keys.has("s") || keys.has("arrowdown") ? 1 : 0);
    const side = (keys.has("d") ? 1 : 0) - (keys.has("a") ? 1 : 0);
    const move = new THREE.Vector3(-Math.sin(yaw), 0, -Math.cos(yaw)).multiplyScalar(fwd)
      .add(new THREE.Vector3(Math.cos(yaw), 0, -Math.sin(yaw)).multiplyScalar(side));
    if (move.lengthSq() > 0) {
      move.normalize().multiplyScalar(1.8 * dt);
      for (const axis of [new THREE.Vector3(move.x, 0, 0), new THREE.Vector3(0, 0, move.z)]) {
        const len = axis.length();
        if (len > 1e-6 && !blocked(camera.position, axis.clone().normalize(), len)) camera.position.add(axis);
      }
    }
    camera.position.y = 1.6;
    camera.rotation.set(pitch, yaw, 0, "YXZ");
  }
  renderer.render(scene, camera);
});
