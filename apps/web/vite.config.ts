import { createReadStream, readdirSync, readFileSync, statSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join, relative, sep } from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

// In dev, the Python server runs on port 8000 (uv run trameo serve --reload).
const api = process.env.TRAMEO_API_URL ?? "http://localhost:8000";

/**
 * Fonts of the whiteboard (ADR 0029), served by Trameo under `/excalidraw/fonts/`
 * (`window.EXCALIDRAW_ASSET_PATH`) instead of a CDN: whiteboards work offline and
 * behind the content security policy.
 */
function excalidrawFonts(): Plugin {
  const require = createRequire(import.meta.url);
  const fonts = join(dirname(require.resolve("@excalidraw/excalidraw")), "fonts");
  const files = (dir: string): string[] =>
    readdirSync(dir).flatMap((name) => {
      const path = join(dir, name);
      return statSync(path).isDirectory() ? files(path) : [path];
    });
  return {
    name: "trameo-excalidraw-fonts",
    configureServer(server) {
      server.middlewares.use("/excalidraw/fonts", (req, res, next) => {
        const path = join(fonts, decodeURIComponent((req.url ?? "").split("?")[0] ?? ""));
        if (!path.startsWith(fonts + sep) || !statSync(path, { throwIfNoEntry: false })?.isFile()) {
          next();
          return;
        }
        res.setHeader("Content-Type", path.endsWith(".woff2") ? "font/woff2" : "font/ttf");
        createReadStream(path).pipe(res);
      });
    },
    generateBundle() {
      for (const path of files(fonts)) {
        this.emitFile({
          type: "asset",
          fileName: `excalidraw/fonts/${relative(fonts, path).split(sep).join("/")}`,
          source: readFileSync(path),
        });
      }
    },
  };
}

export default defineConfig({
  plugins: [react(), tailwindcss(), excalidrawFonts()],
  server: {
    port: 5173,
    proxy: {
      "/api": api,
      "/healthz": api,
      "/readyz": api,
      "/sync": { target: api.replace(/^http/, "ws"), ws: true },
    },
  },
  build: {
    target: "es2023",
    sourcemap: true,
  },
});
