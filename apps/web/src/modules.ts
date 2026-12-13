/**
 * Block modules of this application.
 *
 * The core blocks are built in. Extension modules are installed by an administrator from
 * the interface (#108, ADR 0050): `extensions.ts` loads them before the application
 * starts, then `setExtensions` rebuilds the registry with them. Read `registry` and
 * `modules` when used, never once at import: they change at start.
 */
import { coreModule } from "@trameo/blocks-core";
import { BlockRegistry, type TrameoModule } from "@trameo/editor";

export const builtIn: readonly TrameoModule[] = [coreModule];

export let modules: readonly TrameoModule[] = builtIn;
export let registry = new BlockRegistry(builtIn);
/** Extension module id → the workspaces it is limited to (empty: all of them). */
export let scopes: ReadonlyMap<string, readonly string[]> = new Map();

/**
 * The registry with the extension modules that fit: a module that breaks it (a block
 * declared twice, a refused API range) is left out, not the application.
 */
export function setExtensions(
  extensions: readonly TrameoModule[],
  limits: ReadonlyMap<string, readonly string[]> = new Map(),
): readonly string[] {
  const accepted: TrameoModule[] = [];
  const failed: string[] = [];
  let built = new BlockRegistry(builtIn);
  for (const module of extensions) {
    try {
      const next = new BlockRegistry([...builtIn, ...accepted, module]);
      if (next.modules.length === builtIn.length + accepted.length) {
        failed.push(module.id);
        continue;
      }
      accepted.push(module);
      built = next;
    } catch (error) {
      console.error(`Extension module "${module.id}" left out:`, error);
      failed.push(module.id);
    }
  }
  modules = [...builtIn, ...accepted];
  registry = built;
  scopes = limits;
  return failed;
}

/** Module ids whose entries ("/" menu, toolbar) are hidden in this workspace. */
export function hiddenModules(workspaceId: string | null | undefined): ReadonlySet<string> {
  const hidden = new Set<string>();
  for (const [id, workspaces] of scopes) {
    if (workspaces.length > 0 && (!workspaceId || !workspaces.includes(workspaceId))) {
      hidden.add(id);
    }
  }
  return hidden;
}
