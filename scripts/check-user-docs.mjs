#!/usr/bin/env node
// Checks that docs/users is aligned across languages and with the interface (#46).
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { checkUserDocs, loadCatalogs } from "./user-docs.mjs";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const errors = checkUserDocs({
  docsDir: join(root, "docs", "users"),
  catalogs: loadCatalogs(root),
});

if (errors.length > 0) {
  for (const error of errors) console.error(`docs/users/${error}`);
  console.error(`\n${errors.length} problem(s). Conventions: docs/users/CONTRIBUTING.md`);
  process.exit(1);
}
console.log("docs/users: languages aligned, links and UI labels valid.");
