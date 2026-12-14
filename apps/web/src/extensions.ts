/**
 * Loading the extension modules installed on the server (#108, ADR 0050).
 *
 * The list comes from `/api/v1/modules`, kept for the next start without network. Each
 * module's client entry is an ES module served by Trameo (the strict CSP holds: same
 * origin); the server turns its imports of the shared libraries into reads of
 * `globalThis.__trameoShared`, set here, so that the module uses the application's own
 * React, TipTap and module API. A module that fails to load is left out; its blocks stay
 * in the pages, shown as unsupported.
 */

import type { TrameoModule } from "@trameo/editor";
import * as moduleApi from "@trameo/module-api";
import * as React from "react";
import * as jsxRuntime from "react/jsx-runtime";
import * as ReactDOM from "react-dom";
import { MODULES_KEY } from "./app/account-keys.ts";
import { setExtensions } from "./modules.ts";

const CACHE_KEY = MODULES_KEY;

interface ClientModule {
  id: string;
  version: string;
  sha256: string;
  url: string;
  styles: string[];
  workspace_ids: string[];
}

interface ClientModules {
  safe_mode: boolean;
  modules: ClientModule[];
}

declare global {
  var __trameoShared: Readonly<Record<string, unknown>> | undefined;
}

function exposeShared(): void {
  globalThis.__trameoShared = Object.freeze({
    react: React,
    "react/jsx-runtime": jsxRuntime,
    "react-dom": ReactDOM,
    "@trameo/module-api": moduleApi,
  });
}

async function list(): Promise<ClientModules | null> {
  try {
    const response = await fetch("/api/v1/modules", { credentials: "same-origin" });
    if (response.ok) {
      const found = (await response.json()) as ClientModules;
      try {
        localStorage.setItem(CACHE_KEY, JSON.stringify(found));
      } catch {
        // Storage full or refused: the next start without network loads no module.
      }
      return found;
    }
  } catch {
    // Offline: the list kept from the last start.
  }
  try {
    const kept = localStorage.getItem(CACHE_KEY);
    return kept ? (JSON.parse(kept) as ClientModules) : null;
  } catch {
    return null;
  }
}

function isModule(value: unknown, id: string): value is TrameoModule {
  return typeof value === "object" && value !== null && (value as TrameoModule).id === id;
}

/** Loads the extension modules, then rebuilds the registry. Never throws. */
export async function loadExtensions(): Promise<void> {
  const found = await list();
  if (!found || found.modules.length === 0) return;
  exposeShared();
  for (const entry of found.modules) {
    for (const href of entry.styles ?? []) {
      // Loaded again after a sign-in: each style sheet once.
      if (document.head.querySelector(`link[href="${CSS.escape(href)}"]`)) continue;
      const link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = href;
      document.head.append(link);
    }
  }
  const loaded = await Promise.all(
    found.modules.map(async (entry) => {
      try {
        const namespace = (await import(/* @vite-ignore */ entry.url)) as { default?: unknown };
        if (!isModule(namespace.default, entry.id)) {
          throw new Error(`its default export is not the module "${entry.id}"`);
        }
        return namespace.default;
      } catch (error) {
        console.error(`Extension module "${entry.id}" could not be loaded:`, error);
        return null;
      }
    }),
  );
  setExtensions(
    loaded.filter((module): module is TrameoModule => module !== null),
    new Map(found.modules.map((entry) => [entry.id, entry.workspace_ids])),
  );
}
