/**
 * Reports the findings of the nightly dependency audit (#512) as issues.
 *
 *   node scripts/security-audit/report.mjs <reports-dir> [--dry-run]
 *
 * <reports-dir> holds one folder per audited ref, each with `ref.txt` (the tag or branch)
 * and the reports that exist: `pnpm.json`, `pip.json`, `cargo.json`. One open issue per
 * advisory, labelled `security`, found again by its hidden marker: created, updated, or
 * reopened, never duplicated. With --dry-run, prints what it would do.
 * Uses the `gh` command, with GH_TOKEN and GH_REPO from the environment.
 */
import { execFileSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  checkIgnoreList,
  filterIgnored,
  fromCargo,
  fromPip,
  fromPnpm,
  groupByAdvisory,
  issueBody,
  issueTitle,
  MARKER,
  priorityLabel,
  severityOf,
} from "./findings.mjs";

const [dir, ...flags] = process.argv.slice(2);
if (!dir) throw new Error("usage: report.mjs <reports-dir> [--dry-run]");
const dryRun = flags.includes("--dry-run");

function readJson(path) {
  return existsSync(path) ? JSON.parse(readFileSync(path, "utf8")) : null;
}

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

const IGNORE_LIST = new URL("../../.github/security-audit-ignore.json", import.meta.url);
const ignored = checkIgnoreList(readJson(fileURLToPath(IGNORE_LIST)) ?? []);
const today = new Date().toISOString().slice(0, 10);
const { reported, accepted } = filterIgnored(findings, ignored, today);
console.log(
  `${findings.length} findings, ${accepted.length} accepted, ${reported.length} to report`,
);

const runUrl = process.env.GITHUB_RUN_ID
  ? `${process.env.GITHUB_SERVER_URL}/${process.env.GITHUB_REPOSITORY}/actions/runs/${process.env.GITHUB_RUN_ID}`
  : "local run";

function gh(args, input) {
  return execFileSync("gh", args, { encoding: "utf8", input });
}

const groups = groupByAdvisory(reported);
const existing = groups.length
  ? JSON.parse(
      gh([
        "issue",
        "list",
        "--label",
        "security",
        "--state",
        "all",
        "--limit",
        "500",
        "--json",
        "number,state,body",
      ]),
    )
  : [];

for (const group of groups) {
  const title = issueTitle(group);
  const body = issueBody(group, { runUrl, date: today });
  // The open issue first, then the most recent closed one.
  const match = existing
    // At the start of the body only: the text of an advisory comes later (#525).
    .filter((issue) => issue.body?.startsWith(MARKER(group.key)))
    .sort((a, b) => (a.state === "OPEN" ? -1 : b.state === "OPEN" ? 1 : b.number - a.number))[0];
  if (dryRun) {
    console.log(`\n--- ${match ? `update #${match.number}` : "new issue"}: ${title}\n${body}`);
    continue;
  }
  if (!match) {
    const url = gh(
      [
        "issue",
        "create",
        "--title",
        title,
        "--label",
        "security",
        "--label",
        priorityLabel(severityOf(group.items)),
        "--body-file",
        "-",
      ],
      body,
    );
    console.log(`opened ${url.trim()}`);
    continue;
  }
  gh(["issue", "edit", String(match.number), "--body-file", "-"], body);
  if (match.state !== "OPEN") {
    gh(
      [
        "issue",
        "reopen",
        String(match.number),
        "--comment",
        "Found again by the nightly dependency audit. To accept it, add it to `.github/security-audit-ignore.json`.",
      ],
      undefined,
    );
    console.log(`reopened #${match.number}`);
  } else {
    console.log(`updated #${match.number}`);
  }
}
