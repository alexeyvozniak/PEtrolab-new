import { readFileSync } from "node:fs";
import { basename } from "node:path";
import { tourExamples } from "./tourExamples.mjs";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  define: {
    __PETROLAB_TOUR_EXAMPLES__: JSON.stringify(Object.fromEntries(
      Object.entries(tourExamples).map(([id, [label, path]]) => {
        const mime = path.endsWith(".csv") ? "text/csv" : "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
        const data = readFileSync(new URL("../fixtures/import/" + path, import.meta.url)).toString("base64");
        return [id, { label, name: basename(path), href: `data:${mime};base64,${data}` }];
      }),
    )),
  },
  build: {
    outDir: "dist/client",
  },
  optimizeDeps: {
    include: ["react", "react-dom/client"],
  },
  server: {
    host: "0.0.0.0",
    allowedHosts: ["terminal.local"],
    watch: {
      // Windows locks Rust executables/DLLs during builds and execution.
      // Keep generated native artifacts outside Vite's development watcher.
      ignored: [
        "**/src-tauri/target/**",
        "**/src-tauri/binaries/**",
      ],
    },
    warmup: {
      clientFiles: ["./src/main.jsx"],
    },
  },
  plugins: [react()],
});
