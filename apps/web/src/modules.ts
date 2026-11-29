/**
 * Modules de blocs installés dans cette application.
 *
 * Pour ajouter un module : l'ajouter aux dépendances de `apps/web` (paquet npm ou dossier
 * de `extensions/`), l'importer ici, puis reconstruire l'image. Côté serveur, installer le
 * paquet Python correspondant (voir `docs/modules.md`).
 */
import { coreModule } from "@trameo/blocks-core";
import { BlockRegistry, type TrameoModule } from "@trameo/editor";
import progressModule from "trameo-block-progress";

export const modules: readonly TrameoModule[] = [coreModule, progressModule];

export const registry = new BlockRegistry(modules);
