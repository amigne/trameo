/**
 * The user guide (docs/users, #46) as pages of the GitHub wiki of the repository.
 *
 *   node scripts/user-wiki.mjs <wiki checkout> <tag>
 *
 * The wiki is flat: each page gets a name made of its language and its title
 * ("EN-Getting-started", "FR-Prise-en-main"). Links between pages, anchors kept, point
 * to these names; images point to their copy in the wiki; other files of the repository
 * point to GitHub, at the tag of the release the guide describes (#825). Pages and images
 * of the wiki that no longer exist are removed: the wiki is only written from here.
 */
import {
  copyFileSync,
  existsSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  rmSync,
  statSync,
  writeFileSync,
} from "node:fs";
import { dirname, join, posix, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const DOCS = join(ROOT, "docs/users");
export const REPOSITORY = "amigne/trameo";
const LANGUAGES = { en: "English", fr: "Français" };

function walk(dir, base = dir) {
  return readdirSync(dir)
    .flatMap((name) => {
      const path = join(dir, name);
      return statSync(path).isDirectory() ? walk(path, base) : [relative(base, path)];
    })
    .map((p) => p.split(sep).join("/"))
    .sort();
}

/** Wiki page name of a title: GitHub shows hyphens as spaces. */
export function pageName(lang, title) {
  const clean = title
    .replace(/\s*:\s*/g, " – ")
    .replace(/[\\/?#%*"<>|[\]]/g, "")
    .trim()
    .replace(/\s+/g, "-");
  return `${lang.toUpperCase()}-${clean}`;
}

/** Each Markdown file of each language → its page name. */
export function pageNames(docs) {
  const names = new Map();
  for (const lang of Object.keys(LANGUAGES)) {
    for (const file of walk(join(docs, lang)).filter((f) => f.endsWith(".md"))) {
      const title = readFileSync(join(docs, lang, file), "utf8").match(/^# (.+)$/m)?.[1];
      if (!title) throw new Error(`${lang}/${file}: no title`);
      names.set(`${lang}/${file}`, pageName(lang, title));
    }
  }
  const seen = new Set();
  for (const name of names.values()) {
    if (seen.has(name)) throw new Error(`two pages named ${name}`);
    seen.add(name);
  }
  return names;
}

/** Rewrites the relative links and images of a page of `docs/users/<path>`, at `ref`. */
export function convertLinks(text, path, names, ref) {
  let fence = false;
  return text
    .split("\n")
    .map((line) => {
      if (/^\s*(```|~~~)/.test(line)) fence = !fence;
      if (fence) return line;
      return line.replace(
        /(`[^`]*`)|(!?)\[([^\]]*)\]\(([^)\s]+)\)/g,
        (all, code, bang, label, target) => {
          if (code || /^[a-z]+:|^#/i.test(target)) return all;
          const [file, anchor] = target.split("#");
          const resolved = posix.normalize(posix.join(posix.dirname(path), file));
          let url;
          if (names.has(resolved)) url = names.get(resolved);
          else if (resolved.startsWith("../")) {
            const repoPath = posix.normalize(posix.join("docs/users", resolved));
            url = `https://github.com/${REPOSITORY}/blob/${ref}/${repoPath}`;
          } else if (bang) {
            url = `https://raw.githubusercontent.com/wiki/${REPOSITORY}/${resolved}`;
          } else throw new Error(`${path}: link to ${target} has no page`);
          return `${bang}[${label}](${url}${anchor !== undefined ? `#${anchor}` : ""})`;
        },
      );
    })
    .join("\n");
}

const footer = (
  ref,
) => `This wiki is generated from [docs/users](https://github.com/${REPOSITORY}/tree/${ref}/docs/users) in the repository: change the guide there. · Ce wiki est généré depuis [docs/users](https://github.com/${REPOSITORY}/tree/${ref}/docs/users) dans le dépôt : modifiez le guide là-bas.
`;

/** Files linked from a page, in their order, as paths under docs/users. */
function linkedFiles(docs, file) {
  const text = readFileSync(join(docs, file), "utf8");
  return [...text.matchAll(/\]\(([^)#\s]+\.md)(#[^)]*)?\)/g)]
    .map((m) => posix.normalize(posix.join(posix.dirname(file), m[1])))
    .filter((f, i, all) => all.indexOf(f) === i);
}

function sidebar(names, docs) {
  const lines = [];
  for (const [lang, label] of Object.entries(LANGUAGES)) {
    const title = (file) =>
      readFileSync(join(docs, file), "utf8")
        .match(/^# (.+)$/m)[1]
        .replace(/\s*:\s*/, " – ");
    const link = (file, text = title(file)) => `[${text}](${names.get(file)})`;
    const inOrder = (index) => linkedFiles(docs, index).filter((f) => names.has(f) && f !== index);
    const tutorialIndex = `${lang}/tutorial/README.md`;
    const reference = inOrder(`${lang}/README.md`).filter((f) => f !== tutorialIndex);
    lines.push(
      `### ${link(`${lang}/README.md`, label)}`,
      "",
      ...reference.map((f) => `- ${link(f)}`),
      "",
      `**${link(tutorialIndex)}**`,
      "",
      ...inOrder(tutorialIndex)
        .filter((f) => f.startsWith(`${lang}/tutorial/`))
        .map((f) => `- ${link(f)}`),
      "",
    );
  }
  return lines.join("\n");
}

function home(names) {
  const guide = (lang) => names.get(`${lang}/README.md`);
  return `# Trameo

- **English**: [Trameo user guide](${guide("en")}) · [Tutorial](${names.get("en/tutorial/README.md")})
- **Français** : [Guide d'utilisation de Trameo](${guide("fr")}) · [Tutoriel](${names.get("fr/tutorial/README.md")})
`;
}

/** Writes the whole wiki into `out` (a checkout of the wiki repository), for the tag `ref`. */
export function buildWiki(out, ref, docs = DOCS) {
  const names = pageNames(docs);
  for (const name of readdirSync(out)) {
    if (name === ".git") continue;
    rmSync(join(out, name), { recursive: true, force: true });
  }
  for (const [file, name] of names) {
    const [lang, ...rest] = file.split("/");
    const counterpart = Object.keys(LANGUAGES)
      .filter((other) => other !== lang)
      .map((other) => [other, names.get(`${other}/${rest.join("/")}`)])
      .filter(([, page]) => page)
      .map(([other, page]) => `[${LANGUAGES[other]}](${page})`);
    const text = convertLinks(readFileSync(join(docs, file), "utf8"), file, names, ref);
    const switcher = counterpart.length ? `_${counterpart.join(" · ")}_\n\n` : "";
    writeFileSync(join(out, `${name}.md`), switcher + text);
  }
  for (const lang of Object.keys(LANGUAGES)) {
    const images = join(docs, lang, "images");
    if (!existsSync(images)) continue;
    mkdirSync(join(out, lang, "images"), { recursive: true });
    for (const image of readdirSync(images)) {
      copyFileSync(join(images, image), join(out, lang, "images", image));
    }
  }
  writeFileSync(join(out, "Home.md"), home(names));
  writeFileSync(join(out, "_Sidebar.md"), sidebar(names, docs));
  writeFileSync(join(out, "_Footer.md"), footer(ref));
  return names;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const [out, ref] = process.argv.slice(2);
  if (!out || !ref || !existsSync(out)) {
    console.error("usage: node scripts/user-wiki.mjs <wiki checkout> <tag>");
    process.exit(2);
  }
  const names = buildWiki(resolve(out), ref);
  console.log(`${names.size} pages written to ${out}`);
}
