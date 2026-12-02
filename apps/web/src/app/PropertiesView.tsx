/**
 * "Workspace properties" (ADR 0017, slice 2): the vocabulary of the workspace, with the
 * number of pages carrying each property; rename, merge, delete.
 */
import { Button, cn, Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from "@trameo/ui";
import {
  deleteProperty,
  isKnownPropertyType,
  MAX_PROPERTY_NAME,
  mergeProperty,
  type PropertyRecord,
  propertyUsage,
  renameProperty,
  type TreeSnapshot,
} from "@trameo/workspace";
import { ChevronRight, Combine, MoreHorizontal, Pencil, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import type * as Y from "yjs";
import { Header } from "./Header.tsx";
import { ItemIcon } from "./ItemList.tsx";
import { navigateToPage } from "./navigation.ts";
import { PROPERTY_TYPE_LABEL, TypeIcon } from "./properties.tsx";
import { RetypeSub } from "./retype.tsx";
import { notify } from "./toasts.tsx";
import { pageLabel, useWorkspace } from "./workspace.tsx";

function typeLabel(type: string): string {
  return isKnownPropertyType(type) ? PROPERTY_TYPE_LABEL[type] : type;
}

function uses(count: number): string {
  return count === 0 ? "Aucune page" : count === 1 ? "1 page" : `${count} pages`;
}

export function PropertiesView({ onExpand }: { onExpand?: (() => void) | undefined }) {
  const { doc, tree, properties, settled, canWrite } = useWorkspace();
  const usage = useMemo(() => propertyUsage(tree.pages.values()), [tree]);
  const [sort, setSort] = useState<"name" | "uses">("name");
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => {
    document.title = "Propriétés · Trameo";
  }, []);

  const list = [...properties.properties].sort((a, b) =>
    sort === "uses"
      ? (usage.get(b.id) ?? 0) - (usage.get(a.id) ?? 0) || a.name.localeCompare(b.name, "fr")
      : a.name.localeCompare(b.name, "fr"),
  );
  const unused = list.filter((p) => (usage.get(p.id) ?? 0) === 0).length;

  return (
    <>
      <Header
        onExpand={onExpand}
        crumbs={[{ id: "properties", label: "Propriétés" }]}
        synced={settled}
      />
      <main className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[760px] px-6 pt-16 pb-32 sm:px-12">
          <h1 className="mb-2 text-[32px] leading-tight font-semibold tracking-tight">
            Propriétés de l'espace
          </h1>
          <p className="mb-6 text-fg-muted">
            {list.length === 0
              ? "Aucune propriété pour l'instant : ajoutez-en depuis une page."
              : `${list.length} propriété${list.length > 1 ? "s" : ""}${unused > 0 ? `, dont ${unused} inutilisée${unused > 1 ? "s" : ""}` : ""}. Chaque page ne montre que celles qu'elle porte.`}
          </p>
          {list.length > 0 && (
            <div className="mb-2 flex items-center gap-1 text-[12px] text-fg-muted">
              Trier par
              {(["name", "uses"] as const).map((key) => (
                <button
                  key={key}
                  type="button"
                  aria-pressed={sort === key}
                  onClick={() => setSort(key)}
                  className={cn(
                    "rounded-md px-1.5 py-0.5 hover:bg-bg-hover",
                    sort === key && "bg-bg-hover text-fg",
                  )}
                >
                  {key === "name" ? "nom" : "utilisation"}
                </button>
              ))}
            </div>
          )}
          {/* biome-ignore lint/a11y/noRedundantRoles: Safari drops the list role of unstyled lists */}
          <ul role="list" aria-label="Propriétés" className="flex flex-col border-t border-border">
            {list.map((property) => (
              <PropertyRow
                key={property.id}
                doc={doc}
                tree={tree}
                property={property}
                count={usage.get(property.id) ?? 0}
                others={list.filter((p) => p.id !== property.id && p.type === property.type)}
                editable={canWrite && doc !== null}
                open={open === property.id}
                onToggle={() => setOpen(open === property.id ? null : property.id)}
              />
            ))}
          </ul>
        </div>
      </main>
    </>
  );
}

function PropertyRow({
  doc,
  tree,
  property,
  count,
  others,
  editable,
  open: expanded,
  onToggle,
}: {
  doc: Y.Doc | null;
  tree: TreeSnapshot;
  property: PropertyRecord;
  count: number;
  others: readonly PropertyRecord[];
  editable: boolean;
  open: boolean;
  onToggle: () => void;
}) {
  const [renaming, setRenaming] = useState(false);
  const [confirm, setConfirm] = useState<"delete" | PropertyRecord | null>(null);
  const pages = expanded
    ? [...tree.pages.values()].filter((p) => Object.hasOwn(p.props, property.id))
    : [];
  return (
    <li data-property={property.name} className="border-b border-border py-1.5">
      <div className="flex min-h-8 items-center gap-2">
        <TypeIcon type={property.type} className="text-fg-faint" />
        {renaming && doc ? (
          <input
            // biome-ignore lint/a11y/noAutofocus: opened to rename.
            autoFocus
            aria-label="Nom de la propriété"
            defaultValue={property.name}
            maxLength={MAX_PROPERTY_NAME}
            className="h-7 min-w-0 flex-1 rounded-md border border-accent bg-bg px-1.5 outline-none"
            onBlur={(event) => {
              if (renameProperty(doc, property.id, event.target.value) === "taken") {
                notify("Ce nom est déjà pris.", "error");
              }
              setRenaming(false);
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter") event.currentTarget.blur();
              if (event.key === "Escape") setRenaming(false);
            }}
          />
        ) : (
          <span className="min-w-0 flex-1 truncate font-medium">{property.name}</span>
        )}
        <span className="w-32 shrink-0 text-[12px] text-fg-muted">{typeLabel(property.type)}</span>
        <button
          type="button"
          aria-expanded={expanded}
          disabled={count === 0}
          onClick={onToggle}
          className="flex w-28 shrink-0 items-center justify-end gap-1 rounded-md px-1.5 py-0.5 text-[12px] text-fg-muted tabular-nums hover:bg-bg-hover disabled:hover:bg-transparent"
        >
          {uses(count)}
          {count > 0 && (
            <ChevronRight
              className={cn("size-3.5 transition-transform", expanded && "rotate-90")}
            />
          )}
        </button>
        {editable && (
          <Menu>
            <MenuTrigger asChild>
              <Button variant="ghost" size="icon" aria-label={`Actions sur ${property.name}`}>
                <MoreHorizontal className="size-4" />
              </Button>
            </MenuTrigger>
            <MenuContent align="end">
              <MenuItem icon={Pencil} onSelect={() => setRenaming(true)}>
                Renommer
              </MenuItem>
              {doc && <RetypeSub doc={doc} property={property} />}
              {others.length > 0 && <MenuSeparator />}
              {others.map((other) => (
                <MenuItem key={other.id} icon={Combine} onSelect={() => setConfirm(other)}>
                  Fusionner dans « {other.name} »
                </MenuItem>
              ))}
              <MenuSeparator />
              <MenuItem
                icon={Trash2}
                danger
                onSelect={() => {
                  if (count === 0 && doc) deleteProperty(doc, property.id);
                  else setConfirm("delete");
                }}
              >
                Supprimer
              </MenuItem>
            </MenuContent>
          </Menu>
        )}
      </div>
      {confirm && doc && (
        <div
          role="alert"
          className="mt-1 flex flex-wrap items-center gap-2 rounded-md bg-bg-subtle px-2 py-1.5 text-[13px]"
        >
          <span className="flex-1">
            {confirm === "delete"
              ? `Supprimer « ${property.name} » et ses valeurs sur ${uses(count).toLowerCase()} ?`
              : `Fusionner « ${property.name} » dans « ${confirm.name} » ? Ses valeurs passent dans « ${confirm.name} » ; une page qui a déjà une valeur la garde.`}
          </span>
          <Button
            size="sm"
            className={confirm === "delete" ? "border-danger text-danger" : undefined}
            onClick={() => {
              if (confirm === "delete") {
                deleteProperty(doc, property.id);
              } else {
                const result = mergeProperty(doc, property.id, confirm.id);
                notify(
                  `Fusion faite : ${uses(result.moved).toLowerCase()} déplacée${result.moved > 1 ? "s" : ""}${result.conflicts > 0 ? `, ${result.conflicts} valeur${result.conflicts > 1 ? "s" : ""} déjà remplie${result.conflicts > 1 ? "s" : ""} gardée${result.conflicts > 1 ? "s" : ""}` : ""}.`,
                );
              }
              setConfirm(null);
            }}
          >
            {confirm === "delete" ? "Oui, supprimer" : "Oui, fusionner"}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setConfirm(null)}>
            Annuler
          </Button>
        </div>
      )}
      {expanded && (
        // biome-ignore lint/a11y/noRedundantRoles: Safari drops the list role of unstyled lists
        <ul role="list" aria-label={`Pages avec ${property.name}`} className="mt-1 pl-6">
          {pages.map((page) => (
            <li key={page.id}>
              <button
                type="button"
                onClick={() => navigateToPage(page.id)}
                className="flex h-7 w-full items-center gap-2 rounded-md px-1.5 text-left hover:bg-bg-hover"
              >
                <ItemIcon item={page} className="shrink-0 text-fg-faint" />
                <span className="truncate">{pageLabel(page.title)}</span>
                {tree.isInTrash(page.id) && (
                  <span className="ml-auto text-[12px] text-fg-faint">corbeille</span>
                )}
              </button>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}
