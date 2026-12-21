// Builds the emoji list of the icon picker from emojibase-data (MIT):
//   node apps/web/scripts/emoji-data.mjs
// One file per interface locale (`src/app/emoji/<locale>.json`), loaded on demand.
// Emojis newer than MAX_VERSION are left out: most systems cannot draw them yet.
import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const here = dirname(fileURLToPath(import.meta.url));
const MAX_VERSION = 15.1;
const LOCALES = ["en", "fr"];
const COMPONENT_GROUP = 2;
const TONES = ["1F3FB", "1F3FC", "1F3FD", "1F3FE", "1F3FF"];

for (const locale of LOCALES) {
  const data = require(`emojibase-data/${locale}/data.json`);
  const messages = require(`emojibase-data/${locale}/messages.json`);
  const groups = messages.groups
    .filter((g) => g.order !== COMPONENT_GROUP)
    .map((g) => ({ id: g.order, key: g.key, label: g.message }));
  const emojis = [];
  for (const e of data) {
    if (e.group === undefined || e.group === COMPONENT_GROUP || e.version > MAX_VERSION) continue;
    const row = [e.emoji, e.label, (e.tags ?? []).join("|"), e.group];
    // One skin per tone (emojis with two people of different tones are left out).
    const skins = TONES.map((tone) => {
      const skin = (e.skins ?? []).find((s) => {
        const codes = s.hexcode.split("-").filter((c) => TONES.includes(c));
        return s.version <= MAX_VERSION && codes.length > 0 && codes.every((c) => c === tone);
      });
      return skin?.emoji ?? null;
    });
    if (skins.every((s) => s !== null)) row.push(skins);
    emojis.push(row);
  }
  const out = join(here, "..", "src", "app", "emoji", `${locale}.json`);
  writeFileSync(out, `${JSON.stringify({ groups, emojis })}\n`);
  console.log(locale, emojis.length, "emojis", readFileSync(out).length, "bytes");
}
