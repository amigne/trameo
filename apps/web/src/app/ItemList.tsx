/**
 * Liste d'éléments de l'arbre (contenu d'un dossier, pages d'un tag).
 *
 * C'est la première « vue » en table : les vues des bases de données (ADR 0007) en
 * reprendront la forme (colonnes, ligne cliquable, pastilles de tags).
 */
import { IconGlyph } from "@trameo/editor";
import { cn } from "@trameo/ui";
import type { PageRecord, TagSnapshot, TreeSnapshot } from "@trameo/workspace";
import { FileText, Folder, FolderOpen, Puzzle, Table2 } from "lucide-react";
import { navigateToPage } from "./navigation.ts";
import { TagChip } from "./tags.tsx";
import { itemKindLabel, pageLabel } from "./workspace.tsx";

const dateFormat = new Intl.DateTimeFormat("fr-FR", { dateStyle: "medium" });

export function ItemIcon({
  item,
  open = false,
  className,
}: {
  item: Pick<PageRecord, "kind" | "icon">;
  open?: boolean;
  className?: string;
}) {
  if (item.icon) {
    return (
      <span
        aria-hidden
        className={cn(
          "grid size-4 shrink-0 place-items-center text-[13px] leading-none",
          className,
        )}
      >
        <IconGlyph icon={item.icon} size={15} />
      </span>
    );
  }
  const Icon =
    item.kind === "folder"
      ? open
        ? FolderOpen
        : Folder
      : item.kind === "page"
        ? FileText
        : item.kind === "database"
          ? Table2
          : Puzzle;
  return <Icon aria-hidden className={cn("size-4 shrink-0", className)} />;
}

export function ItemList({
  items,
  tree,
  tags,
  showLocation = false,
  label,
}: {
  items: readonly PageRecord[];
  tree: TreeSnapshot;
  tags: TagSnapshot;
  /** Affiche le chemin de chaque élément (pages d'un tag, venues de partout). */
  showLocation?: boolean;
  label: string;
}) {
  return (
    <div className="overflow-x-auto">
      <table aria-label={label} className="w-full min-w-[520px] border-collapse text-[13px]">
        <thead>
          <tr className="border-b border-border text-left text-[12px] text-fg-faint">
            <th scope="col" className="py-1.5 pr-3 font-medium">
              Titre
            </th>
            <th scope="col" className="w-24 py-1.5 pr-3 font-medium">
              Type
            </th>
            <th scope="col" className="py-1.5 pr-3 font-medium">
              Tags
            </th>
            <th scope="col" className="w-28 py-1.5 font-medium">
              Créé le
            </th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => {
            const location = showLocation
              ? tree
                  .ancestors(item.id)
                  .map((p) => pageLabel(p.title))
                  .join(" › ")
              : "";
            const itemTags = tags.resolve(item.tags);
            return (
              <tr
                key={item.id}
                className="cursor-pointer border-b border-border hover:bg-bg-hover"
                onClick={() => navigateToPage(item.id)}
              >
                <td className="py-1.5 pr-3">
                  <button
                    type="button"
                    onClick={(event) => {
                      event.stopPropagation();
                      navigateToPage(item.id);
                    }}
                    className="flex min-w-0 items-center gap-2 text-left outline-none focus-visible:underline"
                  >
                    <ItemIcon item={item} className="text-fg-muted" />
                    <span className="min-w-0">
                      <span className={cn("block truncate", !item.title.trim() && "text-fg-faint")}>
                        {pageLabel(item.title)}
                      </span>
                      {location && (
                        <span className="block truncate text-[12px] text-fg-faint">{location}</span>
                      )}
                    </span>
                  </button>
                </td>
                <td className="py-1.5 pr-3 text-fg-muted">{itemKindLabel(item.kind)}</td>
                <td className="py-1.5 pr-3">
                  <span className="flex flex-wrap gap-1">
                    {itemTags.map((tag) => (
                      <TagChip key={tag.id} tag={tag} />
                    ))}
                  </span>
                </td>
                <td className="py-1.5 text-fg-muted tabular-nums">
                  {item.createdAt ? dateFormat.format(new Date(item.createdAt)) : "—"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
