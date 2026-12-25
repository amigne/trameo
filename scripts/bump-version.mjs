#!/usr/bin/env node
/**
 * Writes a new version of Trameo into `VERSION`, the single source of truth (#821), and
 * into every other file that carries it (#572): the packages of the web and desktop apps,
 * the Tauri crate and its lock, the server, its lock, the public API documents and the list
 * of releases.
 *
 *   node scripts/bump-version.mjs 0.3.5 [2026-12-24]
 *   node scripts/bump-version.mjs 0.3.6-dev    a version in development
 *   node scripts/bump-version.mjs --check      fails when a file differs from VERSION
 *
 * A pre-release is written 1.0.0-rc.1, as in its tag; the server writes it 1.0.0rc1, and
 * 1.0.0-dev 1.0.0.dev0 (PEP 440). The day (today by default) goes to the list of releases,
 * and the version to `.env.example`, for final versions only.
 */
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const SEMVER = /^\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?$/;

/** The version as Python writes it: 1.0.0-rc.1 → 1.0.0rc1, 1.0.0-dev → 1.0.0.dev0. */
export function pep440(version) {
  const [base, pre] = version.split(/-(.*)/s);
  if (pre === undefined) return base;
  const dev = /^dev\.?(\d*)$/.exec(pre);
  return dev ? `${base}.dev${dev[1] || "0"}` : base + pre.replaceAll(/[-.]/g, "");
}

const PACKAGES = [
  "apps/desktop/package.json",
  "apps/web/package.json",
  "packages/api-client/package.json",
  "packages/blocks-core/package.json",
  "packages/editor/package.json",
  "packages/i18n/package.json",
  "packages/sync/package.json",
  "packages/ui/package.json",
  "packages/workspace/package.json",
];

/** The one match of `pattern`, whose group 1 is the version. */
function findOnce(text, pattern, file) {
  const matches = [...text.matchAll(new RegExp(pattern.source, `${pattern.flags}g`))];
  if (matches.length !== 1) throw new Error(`${file}: ${matches.length} versions found`);
  return matches[0];
}

/** Replaces the version in the one match of `pattern` with `version`. */
function replaceOnce(text, pattern, version, file) {
  const match = findOnce(text, pattern, file);
  const start = match.index + match[0].indexOf(match[1]);
  return text.slice(0, start) + version + text.slice(start + match[1].length);
}

/** Each file and how its version is found: `server` files take the PEP 440 form. */
export const FILES = [
  ...PACKAGES.map((file) => ({ file, pattern: /^ {2}"version": "([^"]+)"/m })),
  {
    file: "apps/desktop/src-tauri/Cargo.toml",
    pattern: /^\[package\][^[]*?^version = "([^"]+)"/ms,
  },
  {
    file: "apps/desktop/src-tauri/Cargo.lock",
    pattern: /^name = "trameo-desktop"\nversion = "([^"]+)"/m,
  },
  {
    file: "server/pyproject.toml",
    pattern: /^\[project\][^[]*?^version = "([^"]+)"/ms,
    server: true,
  },
  { file: "server/src/trameo/__init__.py", pattern: /^__version__ = "([^"]+)"/m, server: true },
  { file: "server/uv.lock", pattern: /^name = "trameo"\nversion = "([^"]+)"/m, server: true },
  {
    file: "docs/api/openapi.json",
    pattern: /^ {2}"info": \{[^}]*?"version": "([^"]+)"/m,
    server: true,
  },
  {
    file: "packages/api-client/openapi.json",
    pattern: /^ {2}"info": \{[^}]*?"version": "([^"]+)"/m,
    server: true,
  },
];

const ENV_VERSION = /^TRAMEO_VERSION=(.+)$/m;

/** The list of releases with `version` released on `day`, added once at its end. */
export function addRelease(text, version, day) {
  if (text.includes(`("${version}", `)) return text;
  return text.replace(
    /(\nRELEASES: tuple\[tuple\[str, str\], \.\.\.\] = \(\n(?: {4}\("[^"]+", "[^"]+"\),\n)*)/,
    `$1    ("${version}", "${day}"),\n`,
  );
}

export function bump(root, version, day) {
  if (!SEMVER.test(version)) {
    throw new Error(`${version} is not a version (X.Y.Z, X.Y.Z-dev or X.Y.Z-rc.N)`);
  }
  for (const { file, pattern, server } of FILES) {
    const path = join(root, file);
    const text = readFileSync(path, "utf8");
    writeFileSync(path, replaceOnce(text, pattern, server ? pep440(version) : version, file));
  }
  if (!version.includes("-")) {
    const path = join(root, "server/src/trameo/build_info.py");
    const text = readFileSync(path, "utf8");
    const added = addRelease(text, pep440(version), day);
    if (added === text && !text.includes(`("${pep440(version)}", `)) {
      throw new Error("server/src/trameo/build_info.py: no list of releases");
    }
    writeFileSync(path, added);
    const example = join(root, ".env.example");
    writeFileSync(
      example,
      replaceOnce(readFileSync(example, "utf8"), ENV_VERSION, version, ".env.example"),
    );
  }
  writeFileSync(join(root, "VERSION"), `${version}\n`);
}

/** What does not match `VERSION`, one line per file; empty when every file agrees. */
export function check(root) {
  const read = (file) => readFileSync(join(root, file), "utf8");
  const version = read("VERSION").trim();
  if (!SEMVER.test(version)) return [`VERSION: "${version}" is not a version`];
  const problems = [];
  for (const { file, pattern, server } of FILES) {
    const expected = server ? pep440(version) : version;
    const found = findOnce(read(file), pattern, file)[1];
    if (found !== expected) problems.push(`${file}: ${found} instead of ${expected}`);
  }
  // The list of releases, `.env.example` and the entries of the changelog (#824) only know
  // published versions.
  const example = findOnce(read(".env.example"), ENV_VERSION, ".env.example")[1];
  if (version.includes("-")) {
    if (example.includes("-")) problems.push(`.env.example: ${example} is not a final version`);
  } else {
    if (example !== version) problems.push(`.env.example: ${example} instead of ${version}`);
    if (!read("server/src/trameo/build_info.py").includes(`("${version}", `)) {
      problems.push(`server/src/trameo/build_info.py: ${version} is not in the list of releases`);
    }
    if (!read("CHANGELOG.md").includes(`\n## [${version}] - `)) {
      problems.push(`CHANGELOG.md: no entry for ${version}`);
    }
  }
  return problems;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const [version, day = new Date().toISOString().slice(0, 10)] = process.argv.slice(2);
  const root = fileURLToPath(new URL("..", import.meta.url));
  if (!version) {
    console.error("usage: node scripts/bump-version.mjs <version> [day] | --check");
    process.exit(2);
  }
  if (version === "--check") {
    const problems = check(root);
    for (const problem of problems) console.error(problem);
    if (problems.length > 0) process.exit(1);
    console.log("Every file carries the version of VERSION.");
  } else {
    bump(root, version, day);
    const final = !version.includes("-");
    console.log(
      `Version ${version} written${final ? "; complete CHANGELOG.md and docs/releases/" : ""}.`,
    );
  }
}
