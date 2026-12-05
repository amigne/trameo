/**
 * Checks of the user documentation (docs/users, #46).
 *
 * Every language directory must mirror the reference one (English):
 * - the same files;
 * - in each Markdown file, the same headings (levels, in order), the same relative links
 *   and the same images (anchors aside, since headings are translated);
 * - relative links and images that resolve to a file, and anchors to an existing heading;
 * - UI labels (bold text) that exist in the message catalogs of that language, so that a
 *   renamed button breaks the documentation instead of leaving it wrong.
 *
 * No dependency: plain Node, run by `pnpm docs:check`.
 */
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, posix, relative, sep } from "node:path";

export const REFERENCE_LANGUAGE = "en";

/** Directories whose `*\/locales/<lang>.json` catalogs hold the texts of the interface. */
const CATALOG_PARENTS = ["apps", "packages", "extensions"];

/**
 * Blanks out what is not prose (fenced code, inline code, HTML comments), keeping the line
 * breaks so that offsets still give the right line numbers.
 */
function blankOut(text) {
  const blank = (s) => s.replace(/[^\n]/g, " ");
  return text
    .replace(/<!--[\s\S]*?-->/g, blank)
    .replace(/^( {0,3})(`{3,}|~{3,})[^\n]*\n[\s\S]*?(?:^ {0,3}\2[^\n]*$|(?![\s\S]))/gm, blank)
    .replace(/(`+)(?!`)[\s\S]*?[^`]\1(?!`)/g, blank);
}

function lineAt(text, offset) {
  let line = 1;
  for (let i = 0; i < offset; i++) if (text.charCodeAt(i) === 10) line++;
  return line;
}

const isExternal = (target) => /^[a-z][a-z0-9+.-]*:/i.test(target) || target.startsWith("//");

/**
 * What the checks compare in one Markdown file.
 * @param {string} text
 * @returns {{
 *   headings: { level: number, text: string, line: number }[],
 *   links: { target: string, line: number }[],
 *   images: { target: string, line: number }[],
 *   labels: { text: string, line: number }[],
 * }}
 */
export function parseMarkdown(text) {
  const prose = blankOut(text);
  const headings = [];
  const links = [];
  const images = [];
  const labels = [];

  for (const m of prose.matchAll(/^ {0,3}(#{1,6})[ \t]+(.*?)[ \t#]*$/gm)) {
    headings.push({ level: m[1].length, text: m[2], line: lineAt(prose, m.index) });
  }

  const linkPattern = /(!?)\[(?:[^\]\\]|\\.)*\]\(\s*<?([^)\s>]+)>?(?:\s+"[^"]*")?\s*\)/g;
  for (const m of prose.matchAll(linkPattern)) {
    const entry = { target: m[2], line: lineAt(prose, m.index) };
    (m[1] ? images : links).push(entry);
  }
  for (const m of prose.matchAll(/<img\b[^>]*\bsrc="([^"]+)"/gi)) {
    images.push({ target: m[1], line: lineAt(prose, m.index) });
  }

  for (const m of prose.matchAll(/\*\*(?!\s)((?:[^*\\]|\\.)+?)(?<!\s)\*\*/g)) {
    labels.push({ text: m[1].replace(/\\(.)/g, "$1"), line: lineAt(prose, m.index) });
  }

  return { headings, links, images, labels };
}

/**
 * Anchors of a file's headings, as GitHub makes them: lowercase, punctuation dropped,
 * spaces turned into hyphens, `-1`, `-2`… added to repeated ones.
 * @param {{ text: string }[]} headings
 * @returns {Set<string>}
 */
export function headingAnchors(headings) {
  const seen = new Map();
  const anchors = new Set();
  for (const { text } of headings) {
    const plain = text
      .replace(/<[^>]+>/g, "")
      .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/[*`]/g, "");
    const base = plain
      .toLowerCase()
      .replace(/[^\p{L}\p{M}\p{N}\p{Pc} -]/gu, "")
      .replace(/ /g, "-");
    const count = seen.get(base) ?? 0;
    seen.set(base, count + 1);
    anchors.add(count === 0 ? base : `${base}-${count}`);
  }
  return anchors;
}

/** A relative link without its anchor, or null for an external link or an anchor alone. */
function localTarget(target) {
  if (isExternal(target)) return null;
  const path = target.split("#")[0];
  return path === "" ? null : decodeURI(path);
}

const escapeRegExp = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/**
 * Tells whether a label is one of the catalog texts. A text with placeholders
 * (`Move “{{name}}”`) matches any value in their place.
 * @param {Iterable<string>} texts
 * @returns {(label: string) => boolean}
 */
export function labelMatcher(texts) {
  const exact = new Set();
  const patterns = [];
  for (const text of texts) {
    const trimmed = text.trim();
    if (trimmed === "") continue;
    if (trimmed.includes("{{")) {
      const source = trimmed
        .split(/\{\{[^}]*\}\}/)
        .map(escapeRegExp)
        .join(".+?");
      patterns.push(new RegExp(`^${source}$`, "s"));
    } else {
      exact.add(trimmed);
    }
  }
  return (label) => exact.has(label) || patterns.some((p) => p.test(label));
}

/**
 * Texts of the interface per language, from every `<parent>/<package>/locales/<lang>.json`.
 * @param {string} root repository root
 * @returns {Map<string, string[]>}
 */
export function loadCatalogs(root) {
  const catalogs = new Map();
  for (const parent of CATALOG_PARENTS) {
    const parentDir = join(root, parent);
    if (!existsSync(parentDir)) continue;
    for (const name of readdirSync(parentDir)) {
      const localesDir = join(parentDir, name, "locales");
      if (!existsSync(localesDir)) continue;
      for (const file of readdirSync(localesDir)) {
        if (!file.endsWith(".json")) continue;
        const lang = file.slice(0, -".json".length);
        const values = Object.values(JSON.parse(readFileSync(join(localesDir, file), "utf8")));
        const texts = catalogs.get(lang) ?? [];
        texts.push(...values.filter((v) => typeof v === "string"));
        catalogs.set(lang, texts);
      }
    }
  }
  return catalogs;
}

/** Files under `dir`, as sorted POSIX paths relative to it. */
function listFiles(dir) {
  const files = [];
  const walk = (current) => {
    for (const name of readdirSync(current)) {
      const path = join(current, name);
      if (statSync(path).isDirectory()) walk(path);
      else files.push(relative(dir, path).split(sep).join("/"));
    }
  };
  walk(dir);
  return files.sort();
}

const counts = (items) => {
  const map = new Map();
  for (const item of items) map.set(item, (map.get(item) ?? 0) + 1);
  return map;
};

/** Items whose count differs between two lists, as "item (2 vs 1)". */
function countDifferences(reference, other) {
  const a = counts(reference);
  const b = counts(other);
  const keys = [...new Set([...a.keys(), ...b.keys()])].sort();
  return keys
    .filter((k) => (a.get(k) ?? 0) !== (b.get(k) ?? 0))
    .map((k) => `${k} (${a.get(k) ?? 0} vs ${b.get(k) ?? 0})`);
}

const headingLabel = (h) => `${"#".repeat(h.level)} ${h.text}`;

/**
 * Runs every check on a documentation directory.
 * @param {{ docsDir: string, catalogs: Map<string, string[]>, reference?: string }} options
 * @returns {string[]} errors, empty when the documentation is aligned
 */
export function checkUserDocs({ docsDir, catalogs, reference = REFERENCE_LANGUAGE }) {
  const errors = [];
  const languages = readdirSync(docsDir)
    .filter((name) => statSync(join(docsDir, name)).isDirectory())
    .sort();
  if (!languages.includes(reference)) {
    return [`${reference}/: reference language directory missing`];
  }

  const files = new Map(languages.map((lang) => [lang, listFiles(join(docsDir, lang))]));
  const parsed = new Map();
  const parse = (lang, file) => {
    const key = `${lang}/${file}`;
    if (!parsed.has(key)) {
      parsed.set(key, parseMarkdown(readFileSync(join(docsDir, lang, file), "utf8")));
    }
    return parsed.get(key);
  };

  for (const lang of languages) {
    const matches = labelMatcher(catalogs.get(lang) ?? []);
    if (!catalogs.has(lang)) errors.push(`${lang}/: no message catalog for this language`);

    for (const file of files.get(lang).filter((f) => f.endsWith(".md"))) {
      const doc = parse(lang, file);
      const where = (line) => `${lang}/${file}:${line}`;

      for (const { target, line } of [...doc.links, ...doc.images]) {
        const path = localTarget(target);
        if (path === null) continue;
        const resolved = join(docsDir, lang, dirname(file), ...path.split(posix.sep));
        if (!existsSync(resolved)) errors.push(`${where(line)}: broken link to ${target}`);
      }
      for (const { target, line } of doc.links) {
        if (isExternal(target) || !target.includes("#")) continue;
        const [path, anchor] = target.split("#");
        const linked = path === "" ? file : posix.join(posix.dirname(file), decodeURI(path));
        if (!linked.endsWith(".md") || !files.get(lang).includes(linked)) continue;
        if (!headingAnchors(parse(lang, linked).headings).has(decodeURI(anchor))) {
          errors.push(`${where(line)}: no heading for the anchor of ${target}`);
        }
      }
      if (catalogs.has(lang)) {
        for (const { text, line } of doc.labels) {
          if (!matches(text)) {
            errors.push(`${where(line)}: “${text}” is not a text of the interface (${lang})`);
          }
        }
      }
    }
  }

  const referenceFiles = files.get(reference);
  for (const lang of languages.filter((l) => l !== reference)) {
    const own = new Set(files.get(lang));
    for (const file of referenceFiles) {
      if (!own.has(file)) errors.push(`${lang}/${file}: missing (exists in ${reference}/)`);
    }
    for (const file of own) {
      if (!referenceFiles.includes(file)) {
        errors.push(`${lang}/${file}: not in ${reference}/ (every language has the same files)`);
      }
    }

    for (const file of referenceFiles.filter((f) => f.endsWith(".md") && own.has(f))) {
      const ref = parse(reference, file);
      const doc = parse(lang, file);
      const at = `${lang}/${file}`;

      const length = Math.max(ref.headings.length, doc.headings.length);
      for (let i = 0; i < length; i++) {
        const a = ref.headings[i];
        const b = doc.headings[i];
        if (a && b && a.level === b.level) continue;
        const expected = a ? `“${headingLabel(a)}” (${reference}/${file}:${a.line})` : "nothing";
        const found = b ? `“${headingLabel(b)}” (line ${b.line})` : "nothing";
        errors.push(`${at}: heading ${i + 1} should match ${expected}, found ${found}`);
        break;
      }

      const targets = (entries) =>
        entries.map((e) => (isExternal(e.target) ? null : e.target.split("#")[0])).filter(Boolean);
      const linkDiff = countDifferences(targets(ref.links), targets(doc.links));
      if (linkDiff.length > 0) {
        errors.push(`${at}: relative links differ from ${reference}/: ${linkDiff.join(", ")}`);
      }
      const imageDiff = countDifferences(targets(ref.images), targets(doc.images));
      if (imageDiff.length > 0) {
        errors.push(`${at}: images differ from ${reference}/: ${imageDiff.join(", ")}`);
      }
    }
  }

  return errors;
}
