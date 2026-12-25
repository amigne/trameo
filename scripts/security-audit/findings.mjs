/**
 * Findings of the nightly dependency audit (#512): reads the reports of pip-audit,
 * `pnpm audit` and `cargo audit`, leaves out the accepted advisories, groups what is left
 * by advisory and writes the issue that reports it. No I/O here: `report.mjs` does it.
 */

/** Hidden in an issue body: finds the open issue of an advisory again on later runs. */
export const MARKER = (key) => `<!-- security-audit:${key} -->`;

const SEVERITIES = ["critical", "high", "moderate", "low", "unknown"];

const PRIORITIES = {
  critical: "priority:critical",
  high: "priority:high",
  moderate: "priority:medium",
  low: "priority:low",
};

/**
 * The priority label of the repository for an advisory severity (#823). An unknown severity
 * counts as medium until someone reads the advisory: low would let it wait for a later version.
 */
export function priorityLabel(severity) {
  return PRIORITIES[severity] ?? "priority:medium";
}

/** Whether a severity fails the CI (#817): medium or higher, or unknown. */
export function blocks(severity) {
  return severity !== "low";
}

/**
 * The findings with the severities that their tool leaves out (pip-audit and cargo-audit
 * give none), looked up by GHSA or CVE id. `lookup(id)` gives the severity as GitHub writes
 * it, or null; each id is asked once.
 */
export function completeSeverities(findings, lookup) {
  const known = new Map();
  const ask = (id) => {
    if (!known.has(id)) {
      const found = lookup(id);
      const severity = found === "medium" ? "moderate" : found;
      known.set(id, SEVERITIES.includes(severity) ? severity : "unknown");
    }
    return known.get(id);
  };
  return findings.map((finding) => {
    if (finding.severity !== "unknown") return finding;
    // Only plain ids: they become an address (#525).
    const ids = finding.ids.filter((id) => /^(GHSA(-[a-z0-9]{4}){3}|CVE-\d{4}-\d+)$/.test(id));
    const severity = ids.map(ask).find((found) => found !== "unknown");
    return severity ? { ...finding, severity } : finding;
  });
}

/** The advisory key shared by every tool: its GHSA id when it has one. */
function keyOf(id, aliases) {
  const key = [id, ...aliases].find((name) => name?.startsWith("GHSA-")) ?? id;
  // Written in the issue marker and title: plain characters only (#525).
  return String(key ?? "").replace(/[^A-Za-z0-9._-]/g, "_");
}

/**
 * One finding: an advisory affecting a package at a version, in one lockfile of one ref
 * (a release tag or a development branch).
 * @typedef {{ key: string, ids: string[], ecosystem: string, lockfile: string, ref: string,
 *   package: string, version: string, title: string, url: string, severity: string,
 *   fixed: string, paths: string[] }} Finding
 */

/** npm also has "info", under "low". */
function npmSeverity(severity) {
  if (severity === "info") return "low";
  return SEVERITIES.includes(severity) ? severity : "unknown";
}

/** `pnpm audit --json`. */
export function fromPnpm(report, ref) {
  const out = [];
  for (const advisory of Object.values(report?.advisories ?? {})) {
    const id = advisory.github_advisory_id || `NPM-${advisory.id}`;
    for (const found of advisory.findings ?? []) {
      out.push({
        key: keyOf(id, []),
        ids: [id],
        ecosystem: "npm",
        lockfile: "pnpm-lock.yaml",
        ref,
        package: advisory.module_name,
        version: found.version,
        title: advisory.title ?? "",
        url: advisory.url ?? "",
        severity: npmSeverity(advisory.severity),
        fixed: advisory.patched_versions ?? "",
        paths: (found.paths ?? []).slice(0, 5),
      });
    }
  }
  return out;
}

/** `pip-audit --format json`: it gives no severity (see `completeSeverities`). */
export function fromPip(report, ref) {
  const out = [];
  for (const dependency of report?.dependencies ?? []) {
    for (const vuln of dependency.vulns ?? []) {
      const aliases = vuln.aliases ?? [];
      out.push({
        key: keyOf(vuln.id, aliases),
        ids: [vuln.id, ...aliases],
        ecosystem: "PyPI",
        lockfile: "server/uv.lock",
        ref,
        package: dependency.name,
        version: dependency.version,
        title: (vuln.description ?? "").split("\n")[0].slice(0, 200),
        url: `https://osv.dev/vulnerability/${vuln.id}`,
        severity: "unknown",
        fixed: (vuln.fix_versions ?? []).join(", "),
        paths: [],
      });
    }
  }
  return out;
}

/**
 * `cargo audit --json`: only the vulnerabilities. Its warnings (unmaintained, unsound,
 * yanked crates) open no issue.
 */
export function fromCargo(report, ref) {
  return (report?.vulnerabilities?.list ?? []).map((item) => {
    const advisory = item.advisory ?? {};
    const aliases = advisory.aliases ?? [];
    return {
      key: keyOf(advisory.id, aliases),
      ids: [advisory.id, ...aliases],
      ecosystem: "crates.io",
      lockfile: "apps/desktop/src-tauri/Cargo.lock",
      ref,
      package: item.package?.name ?? advisory.package,
      version: item.package?.version ?? "",
      title: advisory.title ?? "",
      url: advisory.url || `https://rustsec.org/advisories/${advisory.id}`,
      severity: SEVERITIES.includes(advisory.severity) ? advisory.severity : "unknown",
      fixed: (item.versions?.patched ?? []).join(", "),
      paths: [],
    };
  });
}

/**
 * Splits findings between those to report and those accepted. An accepted advisory names
 * one of the ids of the finding; past its review date it is reported again.
 * @param {Finding[]} findings
 * @param {{ id: string, reason: string, review_by: string }[]} ignored
 * @param {string} today YYYY-MM-DD
 */
export function filterIgnored(findings, ignored, today) {
  const reported = [];
  const accepted = [];
  for (const finding of findings) {
    const entry = ignored.find((item) => finding.ids.includes(item.id));
    if (entry && entry.review_by >= today) accepted.push(finding);
    else reported.push(entry ? { ...finding, reviewOverdue: entry } : finding);
  }
  return { reported, accepted };
}

/** The ignore list: every entry has an id, a reason and a review date. */
export function checkIgnoreList(list) {
  if (!Array.isArray(list)) throw new Error("the ignore list must be an array");
  for (const entry of list) {
    for (const field of ["id", "reason", "review_by"]) {
      if (typeof entry?.[field] !== "string" || entry[field].trim() === "") {
        throw new Error(`ignore entry ${JSON.stringify(entry)}: "${field}" missing`);
      }
    }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(entry.review_by)) {
      throw new Error(`ignore entry ${entry.id}: review_by must be YYYY-MM-DD`);
    }
  }
  return list;
}

/** Findings grouped by advisory, most severe first. */
export function groupByAdvisory(findings) {
  const groups = new Map();
  for (const finding of findings) {
    const group = groups.get(finding.key) ?? [];
    group.push(finding);
    groups.set(finding.key, group);
  }
  const rank = (group) => Math.min(...group.map((f) => SEVERITIES.indexOf(f.severity)));
  return [...groups.entries()]
    .map(([key, items]) => ({ key, items }))
    .sort((a, b) => rank(a.items) - rank(b.items) || a.key.localeCompare(b.key));
}

/** The worst severity of a group. */
export function severityOf(items) {
  return SEVERITIES[Math.min(...items.map((f) => SEVERITIES.indexOf(f.severity)))];
}

export function issueTitle({ key, items }) {
  const packages = [...new Set(items.map((f) => f.package))].join(", ");
  return `Security audit: ${packages} — ${key}`;
}

const cell = (text) => String(text).replaceAll("|", "\\|").replaceAll("\n", " ");

/**
 * Text of an advisory, written as code: an `@name` in it notifies no one, and HTML or
 * Markdown in it stays text (#525).
 */
const code = (text) => `\`${cell(String(text).replaceAll("`", "'"))}\``;

/** The advisory's page, only as an https link (#525). */
const link = (label, url) =>
  /^https:\/\/[^\s()<>]+$/.test(String(url ?? "")) ? `[${label}](${url})` : label;

/** The issue body of an advisory: what to act on, and the marker of later runs. */
export function issueBody({ key, items }, { runUrl, date }) {
  const [first] = items;
  const ids = [...new Set(items.flatMap((f) => f.ids))].filter(Boolean);
  const overdue = items.find((f) => f.reviewOverdue)?.reviewOverdue;
  const rows = items
    .map(
      (f) =>
        `| ${code(f.ref)} | ${cell(f.ecosystem)} | ${code(f.lockfile)} | ${code(f.package)} | ${code(f.version)} | ${code(f.fixed || "none yet")} |`,
    )
    .join("\n");
  const paths = items.flatMap((f) => f.paths.map((p) => `- ${code(f.ref)}: ${code(p)}`));
  const head = [
    `**Advisory**: ${link(key, first.url)}: ${first.title ? code(first.title) : "no title"}`,
    `**Severity**: ${severityOf(items)}`,
  ];
  const others = ids.filter((id) => id !== key);
  if (others.length) head.push(`**Also known as**: ${others.map(code).join(", ")}`);
  const sections = [
    `${MARKER(key)}\nFound by the nightly dependency audit (#512).`,
    head.join("  \n"),
    "| Ref | Ecosystem | Lockfile | Package | Version | Fixed in |\n| --- | --- | --- | --- | --- | --- |\n" +
      rows,
  ];
  if (paths.length) sections.push(`**Dependency paths**\n\n${paths.join("\n")}`);
  if (overdue) {
    sections.push(
      `**Accepted until ${overdue.review_by}, review overdue.** Reason given: ${overdue.reason}`,
    );
  }
  sections.push(
    "## What to do",
    "- Raise the package to a fixed version on the development branch, and in a patch release when the latest release is affected.\n" +
      "- Or, if it does not apply to Trameo, accept it in `.github/security-audit-ignore.json` with a reason and a review date (see `docs/security-audit.md`).",
    `Last seen ${date} ([run](${runUrl})). Later runs update this issue rather than open another.`,
  );
  return sections.join("\n\n");
}
