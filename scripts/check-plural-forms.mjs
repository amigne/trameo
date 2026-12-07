#!/usr/bin/env node
// Checks the English catalog of the current package for singular forms left as the plural (#120).
import { readFileSync } from "node:fs";
import { SAME_SINGULAR, sameSingularKeys } from "./plural-forms.mjs";

const path = "locales/en.json";
const keys = sameSingularKeys(JSON.parse(readFileSync(path, "utf8")));

if (keys.length > 0) {
  for (const key of keys) console.error(`${path}: "${key}_one" is the same as "${key}_other"`);
  console.error(
    `\n${keys.length} singular form(s) to write. If one is meant to read like the plural, add its key to SAME_SINGULAR in scripts/plural-forms.mjs.`,
  );
  process.exit(1);
}
console.log(`${path}: singular forms written (${SAME_SINGULAR.size} intended as the plural).`);
