/**
 * Block modules installed in this application.
 *
 * To add a module: add it to the dependencies of `apps/web` (npm package or a folder of
 * `extensions/`), import it here, then rebuild the image. On the server, install the
 * matching Python package (see `docs/modules.md`).
 */
import { coreModule } from "@trameo/blocks-core";
import { BlockRegistry, type TrameoModule } from "@trameo/editor";
import progressModule from "trameo-block-progress";

export const modules: readonly TrameoModule[] = [coreModule, progressModule];

export const registry = new BlockRegistry(modules);
