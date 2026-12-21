/**
 * The manifest of an extension module, `trameo-module.json` (#226, ADR 0048): the same
 * rules as `trameo.core.modules.manifest` on the server, checked on the shared cases of
 * `fixtures/modules/manifests.json`.
 */
import { supportsApi } from "@trameo/editor";

export const MANIFEST_FILE = "trameo-module.json";

/** Permissions a module may declare: informative in this version (shown, recorded). */
export const PERMISSIONS: Readonly<Record<string, string>> = {
  network: "calls services outside Trameo",
  files: "reads or adds attached files",
  notifications: "notifies members",
  pages: "reads and changes pages beyond the one it is used in",
  workspaces: "reads other workspaces",
  secrets: "stores secrets (keys, tokens)",
};

const ID = /^[a-z][a-z0-9-]{1,39}$/;
const SEMVER = /^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$/;
const TYPE = /^[A-Za-z][A-Za-z0-9_]{0,63}$/;
const ENTRY = /^[A-Za-z_][\w.]*:[A-Za-z_]\w*$/;
const LANG = /^[a-z]{2}(?:-[A-Z]{2})?$/;
const RESERVED = new Set(["core", "trameo", "x"]);

export class ManifestError extends Error {
  constructor(
    readonly where: string,
    readonly reason: string,
  ) {
    super(`${where}: ${reason}`);
  }
}

export interface Contributions {
  readonly blocks: readonly string[];
  readonly marks: readonly string[];
  readonly triggers: readonly string[];
  readonly conditions: readonly string[];
  readonly actions: readonly string[];
}

export interface Manifest {
  readonly id: string;
  readonly name: string;
  readonly version: string;
  readonly author: string;
  readonly source: string;
  readonly license: string;
  readonly api: string;
  readonly description: string;
  /** Client entry point: an ES module, relative to the module's folder. */
  readonly client: string | null;
  readonly wheels: readonly string[];
  readonly blocksEntry: string | null;
  readonly automationsEntry: string | null;
  readonly contributes: Contributions;
  readonly permissions: readonly string[];
  readonly translations: readonly string[];
}

type Json = Record<string, unknown>;

function isObject(value: unknown): value is Json {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function text(data: Json, name: string, limit = 200, required = true): string {
  const value = data[name];
  if ((value === undefined || value === null) && !required) return "";
  if (typeof value !== "string" || !value.trim())
    throw new ManifestError(name, "a text is expected");
  if (value.length > limit) throw new ManifestError(name, `at most ${limit} characters`);
  return value.trim();
}

function names(data: unknown, where: string, pattern: RegExp): string[] {
  if (data === undefined || data === null) return [];
  if (!Array.isArray(data) || !data.every((v) => typeof v === "string")) {
    throw new ManifestError(where, "a list of texts is expected");
  }
  for (const value of data as string[]) {
    if (!pattern.test(value)) throw new ManifestError(where, `“${value}” is not valid`);
  }
  if (new Set(data).size !== data.length) throw new ManifestError(where, "a name appears twice");
  return data as string[];
}

function relative(value: unknown, where: string): string {
  if (typeof value !== "string" || !value || value.startsWith("/") || value.includes("\\")) {
    throw new ManifestError(where, "a path relative to the module is expected");
  }
  if (value.split("/").some((part) => part === "" || part === "." || part === "..")) {
    throw new ManifestError(where, "a path relative to the module is expected");
  }
  return value;
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** A manifest from its JSON; throws `ManifestError`. */
export function parseManifest(data: unknown): Manifest {
  if (!isObject(data)) throw new ManifestError("manifest", "an object is expected");
  const id = text(data, "id", 40);
  if (!ID.test(id) || RESERVED.has(id)) {
    throw new ManifestError("id", "lowercase letters, digits and hyphens, not a reserved name");
  }
  const version = text(data, "version", 40);
  if (!SEMVER.test(version)) throw new ManifestError("version", "a version like 1.2.3 is expected");
  const source = text(data, "source", 500);
  if (!source.startsWith("https://")) {
    throw new ManifestError("source", "an https:// address is expected");
  }
  const api = text(data, "api", 60);
  try {
    supportsApi(api, "0.0.0");
  } catch (error) {
    throw new ManifestError("api", (error as Error).message);
  }
  const client =
    data.client === undefined || data.client === null ? null : relative(data.client, "client");
  const server = data.server ?? {};
  if (!isObject(server)) throw new ManifestError("server", "an object is expected");
  const wheels = server.wheels ?? [];
  if (!Array.isArray(wheels))
    throw new ManifestError("server.wheels", "a list of paths is expected");
  const wheelPaths = wheels.map((w) => relative(w, "server.wheels"));
  if (!wheelPaths.every((w) => w.endsWith(".whl"))) {
    throw new ManifestError("server.wheels", "Python wheels (.whl) are expected");
  }
  const entry = (name: string): string | null => {
    const value = server[name];
    if (value === undefined || value === null) return null;
    if (typeof value !== "string" || !ENTRY.test(value)) {
      throw new ManifestError(`server.${name}`, "an entry point like package.module:object");
    }
    return value;
  };
  const blocksEntry = entry("blocks");
  const automationsEntry = entry("automations");
  if ((blocksEntry || automationsEntry) && wheelPaths.length === 0) {
    throw new ManifestError("server.wheels", "the server side comes in a wheel");
  }
  const contributes = data.contributes ?? {};
  if (!isObject(contributes)) throw new ManifestError("contributes", "an object is expected");
  const automations = contributes.automations ?? {};
  if (!isObject(automations)) {
    throw new ManifestError("contributes.automations", "an object is expected");
  }
  const entryId = new RegExp(`^x\\.${escapeRegExp(id)}\\.[a-z0-9_.-]+$`);
  const contributions: Contributions = {
    blocks: names(contributes.blocks, "contributes.blocks", TYPE),
    marks: names(contributes.marks, "contributes.marks", TYPE),
    triggers: names(automations.triggers, "contributes.automations.triggers", entryId),
    conditions: names(automations.conditions, "contributes.automations.conditions", entryId),
    actions: names(automations.actions, "contributes.automations.actions", entryId),
  };
  if (client === null && wheelPaths.length === 0) {
    throw new ManifestError("manifest", "a client or a server side is expected");
  }
  const permissions = names(data.permissions, "permissions", /^[a-z]+$/);
  const unknown = permissions.filter((p) => !Object.hasOwn(PERMISSIONS, p));
  if (unknown.length > 0) throw new ManifestError("permissions", `unknown: ${unknown.join(", ")}`);
  return {
    id,
    name: text(data, "name", 80),
    version,
    author: text(data, "author", 120),
    source,
    license: text(data, "license", 60),
    api,
    description: text(data, "description", 500, false),
    client,
    wheels: wheelPaths,
    blocksEntry,
    automationsEntry,
    contributes: contributions,
    permissions,
    translations: names(data.translations, "translations", LANG),
  };
}
