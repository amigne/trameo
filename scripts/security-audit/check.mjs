/**
 * Fails when a dependency has a known vulnerability of medium severity or higher (#817).
 *
 *   node scripts/security-audit/check.mjs <reports-dir>
 *
 * <reports-dir> is laid out as for report.mjs. A severity that stays unknown fails too. An
 * advisory accepted in .github/security-audit-ignore.json passes until its review date.
 */
import { blocks, groupByAdvisory, severityOf } from "./findings.mjs";
import { readFindings } from "./reports.mjs";

const [dir] = process.argv.slice(2);
if (!dir) throw new Error("usage: check.mjs <reports-dir>");

const { findings, accepted, reported } = readFindings(dir);
const groups = groupByAdvisory(reported);
// One line, plain text: an advisory cannot write a command of the workflow in the log.
const plain = (text) => String(text).replace(/\s+/g, " ").trim();
for (const { key, items } of groups) {
  const severity = severityOf(items);
  const packages = [...new Set(items.map((f) => `${f.package} ${f.version} (${f.lockfile})`))];
  const fixed = [...new Set(items.map((f) => f.fixed).filter(Boolean))].join(", ") || "none yet";
  const overdue = items.find((f) => f.reviewOverdue)?.reviewOverdue;
  console.log(
    plain(
      `- ${blocks(severity) ? "FAIL" : "warning"} ${key} [${severity}] ${packages.join(", ")}: ` +
        `${items[0].title}. Fixed in: ${fixed}. ${items[0].url}` +
        (overdue ? ` Accepted until ${overdue.review_by}: review overdue.` : ""),
    ),
  );
}
const failing = groups.filter(({ items }) => blocks(severityOf(items)));
console.log(
  `${findings.length} findings, ${accepted.length} accepted, ${failing.length} advisories to fix`,
);
if (failing.length > 0) {
  console.log("Raise the package, or accept the advisory: see docs/security-audit.md.");
  process.exit(1);
}
