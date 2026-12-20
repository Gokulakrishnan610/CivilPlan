// Builds the offline viewer for client packages into the engine package
// (engine/civilplan_engine/render/client_viewer.js), as one self-contained script.
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

export default defineConfig({
  build: {
    lib: {
      entry: fileURLToPath(new URL("./src/client/viewer.ts", import.meta.url)),
      formats: ["iife"],
      name: "CivilPlanViewer",
      fileName: () => "client_viewer.js",
    },
    outDir: fileURLToPath(new URL("../../engine/civilplan_engine/render", import.meta.url)),
    emptyOutDir: false,
    minify: true,
    sourcemap: false,
  },
});
