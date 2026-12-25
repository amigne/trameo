/**
 * What report.mjs (every night, #512) and check.mjs (in the CI, #817) share: the reports of
 * a folder, the severities that the tools leave out, and the accepted advisories.
 */
import { execFileSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  checkIgnoreList,
  completeSeverities,
  filterIgnored,
  fromCargo,
  fromPip,
  fromPnpm,
} from "./findings.mjs";

const IGNORE_LIST = new URL("../../.github/security-audit-ignore.json", import.meta.url);

function readJson(path) {
  return existsSync(path) ? JSON.parse(readFileSync(path, "utf8")) : null;
}

/** The severity GitHub gives an advisory (GHSA or CVE id), or null. Uses `gh`. */
function severityOnGitHub(id) {
  const path = id.startsWith("GHSA-") ? `/advisories/${id}` : `/advisories?cve_id=${id}`;
  try {
    const answer = JSON.parse(
      execFileSync("gh", ["api", path], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }),
    );
    return (Array.isArray(answer) ? answer[0] : answer)?.severity ?? null;
  } catch {
    // Unknown to GitHub, or GitHub does not answer: the severity stays unknown.
    return null;
  }
}

/**
 * The findings of `dir`, one folder per audited ref with its `ref.txt` and its reports,
 * split between those to report and those accepted.
 */
export function readFindings(dir) {
  const findings = [];
  for (const name of readdirSync(dir).sort()) {
    const folder = join(dir, name);
    if (!existsSync(join(folder, "ref.txt"))) continue;
    const ref = readFileSync(join(folder, "ref.txt"), "utf8").trim();
    findings.push(
      ...fromPnpm(readJson(join(folder, "pnpm.json")), ref),
      ...fromPip(readJson(join(folder, "pip.json")), ref),
      ...fromCargo(readJson(join(folder, "cargo.json")), ref),
    );
  }
  const ignored = checkIgnoreList(readJson(fileURLToPath(IGNORE_LIST)) ?? []);
  const today = new Date().toISOString().slice(0, 10);
  const complete = completeSeverities(findings, severityOnGitHub);
  return { findings, today, ...filterIgnored(complete, ignored, today) };
}
