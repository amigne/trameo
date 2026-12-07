import { execFileSync } from "node:child_process";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In dev, the Python server runs on port 8000 (uv run trameo serve --reload).
const api = process.env.TRAMEO_API_URL ?? "http://localhost:8000";

function git(...args: string[]): string | null {
  try {
    return execFileSync("git", args, {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
    }).trim();
  } catch {
    return null;
  }
}

/**
 * What the About window says of this build (#151). The Docker images have no .git:
 * they receive TRAMEO_BUILD_COMMIT and TRAMEO_BUILD_RELEASE as build arguments.
 * Elsewhere, git answers: a release is a commit tagged v<something>.
 */
function buildInfo() {
  const commit = process.env.TRAMEO_BUILD_COMMIT?.trim() || git("rev-parse", "HEAD") || "";
  const releaseEnv = process.env.TRAMEO_BUILD_RELEASE?.trim().toLowerCase();
  const release = releaseEnv
    ? ["1", "true", "yes"].includes(releaseEnv)
    : git("describe", "--exact-match", "--tags", "--match", "v*") !== null;
  return { commit: commit.slice(0, 12), release, date: new Date().toISOString() };
}

export default defineConfig({
  plugins: [react(), tailwindcss()],
  define: {
    __TRAMEO_BUILD__: JSON.stringify(buildInfo()),
  },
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
