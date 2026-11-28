import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// En dev, le serveur Python tourne sur le port 8000 (uv run trameo serve --reload).
const api = process.env.TRAMEO_API_URL ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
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
