// Speaks src/narration.json with Kokoro (local, offline) into public/voice/*.wav and writes src/voice-durations.json.
// Uses the Kokoro model and library already installed for Demo Studio (~/Downloads/Project2Video), like the Rova videos.
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
const P = process.env.KOKORO_MODULES || path.join(process.env.HOME, "Downloads/Project2Video/node_modules/.pnpm/kokoro-js@1.2.1/node_modules");
const { KokoroTTS } = await import(path.join(P, "kokoro-js/dist/kokoro.js"));
const { env } = await import(path.join(P, "@huggingface/transformers/dist/transformers.node.mjs"));
env.cacheDir = path.join(process.env.HOME, "Downloads/Project2Video/.dev-data/models");
env.allowRemoteModels = false;
const voice = process.env.VOICE || "af_heart";
const root = path.resolve(path.dirname(new URL(import.meta.url).pathname), "..");
const narration = JSON.parse(fs.readFileSync(path.join(root, "src/narration.json"), "utf8"));
const tts = await KokoroTTS.from_pretrained("onnx-community/Kokoro-82M-v1.0-ONNX", { dtype: "q8", device: "cpu" });
const durations = {};
for (const [set, lines] of Object.entries(narration)) {
  durations[set] = {};
  for (const [scene, text] of Object.entries(lines)) {
    const id = set + "-" + scene.toLowerCase().replace(/[^a-z0-9]+/g, "-");
    const raw = path.join(root, "public/voice", id + ".raw.wav");
    const out = path.join(root, "public/voice", id + ".wav");
    const audio = await tts.generate(text, { voice, speed: 1.0 });
    await audio.save(raw);
    // Even loudness for every line, 48 kHz.
    execFileSync("ffmpeg", ["-v", "error", "-y", "-i", raw, "-af", "loudnorm=I=-16:TP=-1.5:LRA=7", "-ar", "48000", out]);
    fs.unlinkSync(raw);
    const seconds = Number(execFileSync("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out]).toString());
    durations[set][scene] = { file: "voice/" + id + ".wav", seconds };
    console.log(set, scene, seconds.toFixed(1) + "s");
  }
}
fs.writeFileSync(path.join(root, "src/voice-durations.json"), JSON.stringify(durations, null, 2) + "\n");
