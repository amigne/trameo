import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In dev, the Python server runs on port 8000 (uv run trameo serve --reload).
const api = process.env.TRAMEO_API_URL ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      "/api": api,
      "/healthz": api,
      "/readyz": api,
      "/.well-known/oauth-protected-resource": api,
      "/.well-known/oauth-authorization-server": api,
      "/sync": { target: api.replace(/^http/, "ws"), ws: true },
    },
  },
  build: {
    target: "es2023",
    // No source maps in a build that is served: they would name the exact version of every
    // dependency. TRAMEO_SOURCEMAP=1 makes them for a local build being debugged.
    sourcemap: process.env.TRAMEO_SOURCEMAP === "1",
  },
});
