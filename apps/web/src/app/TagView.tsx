/** A tag: the pages that carry it, and its management (name, color, deletion). */
import { Button } from "@trameo/ui";
import { deleteTag, renameTag, setTagColor } from "@trameo/workspace";
import { Tag, Trash2 } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { useDocumentTitle } from "./document-title.ts";
import { CenteredMessage, Header } from "./Header.tsx";
import { ItemList } from "./ItemList.tsx";
import { t } from "./i18n.ts";
import { navigate, tagPath } from "./navigation.ts";
import { ColorPicker, TagDot } from "./tags.tsx";
import { useWorkspace } from "./workspace.tsx";

export function TagView({
  tagId,
  onExpand,
}: {
  tagId: string;
  onExpand?: (() => void) | undefined;
}) {
  const { doc, tree, tags, canWrite, settled, synced } = useWorkspace();
  const tag = tags.get(tagId);
  const [name, setName] = useState(tag?.name ?? "");
  const [error, setError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  // Tag merged with a namesake: follow the one that wins.
  useEffect(() => {
    if (tag && tag.id !== tagId) navigate(tagPath(tag.id), { replace: true });
  }, [tag, tagId]);
  useEffect(() => {
    if (tag) setName(tag.name);
  }, [tag]);
  useDocumentTitle(tag ? t("Tag {{name}}", { name: tag.name }) : t("Tag"));

  if (!tag || !doc) {
    return (
      <>
        <Header onExpand={onExpand} crumbs={[]} synced={settled} />
        <CenteredMessage>
          {settled ? (
            <>
              <p>{t("This tag does not exist, or it was deleted.")}</p>
              <Button onClick={() => navigate("/")}>{t("Back to home")}</Button>
            </>
          ) : (
            <p>{t("Loading…")}</p>
          )}
        </CenteredMessage>
      </>
    );
  }

  const pages = tree.tagged(tags.aliases(tag.id));
  const rename = (event?: FormEvent) => {
    event?.preventDefault();
    const result = renameTag(doc, tag.id, name);
    if (result === "taken") setError(t("Another tag already has this name."));
    else if (result === "empty") {
      setError(null);
      setName(tag.name);
    } else setError(null);
  };

  return (
    <>
      <Header
        onExpand={onExpand}
        crumbs={[{ id: `tag-${tag.id}`, label: t("Tag: {{name}}", { name: tag.name }) }]}
        synced={synced}
      />
      <main data-tab-scroll className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[960px] px-6 pt-16 pb-32 sm:px-12">
          <div className="mb-2 flex items-center gap-2 text-[13px] text-fg-muted">
            <Tag className="size-4" />
            {t("Tag")}
          </div>
          <div className="mb-4 flex items-center gap-3">
            <TagDot color={tag.color} className="size-4" />
            {canWrite ? (
              <form onSubmit={rename} className="min-w-0 flex-1">
                <input
                  aria-label={t("Tag name")}
                  value={name}
                  maxLength={60}
                  onChange={(event) => setName(event.target.value)}
                  onBlur={() => rename()}
                  className="w-full bg-transparent text-[32px] leading-tight font-semibold tracking-tight outline-none"
                />
              </form>
            ) : (
              <h1 className="text-[32px] leading-tight font-semibold tracking-tight">{tag.name}</h1>
            )}
          </div>
          {error && (
            <p role="alert" className="mb-3 text-[13px] text-danger">
              {error}
            </p>
          )}
          {canWrite && (
            <div className="mb-6 flex flex-wrap items-center gap-3">
              <ColorPicker
                label={t("Tag color")}
                value={tag.color}
                onChange={(color) => setTagColor(doc, tag.id, color)}
              />
              <div className="ml-auto flex items-center gap-2">
                {confirmDelete ? (
                  <>
                    <span className="text-[13px] text-fg-muted">
                      {pages.length
                        ? t("Delete this tag and remove it from {{count}} pages?", {
                            count: pages.length,
                          })
                        : t("Delete this tag?")}
                    </span>
                    <Button
                      size="sm"
                      className="border-danger text-danger"
                      onClick={() => {
                        deleteTag(doc, tag.id);
                        navigate("/");
                      }}
                    >
                      {t("Yes, delete")}
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => setConfirmDelete(false)}>
                      {t("Cancel")}
                    </Button>
                  </>
                ) : (
                  <Button size="sm" onClick={() => setConfirmDelete(true)}>
                    <Trash2 className="size-3.5" />
                    {t("Delete the tag")}
                  </Button>
                )}
              </div>
            </div>
          )}
          {pages.length === 0 ? (
            <p className="border-t border-border pt-4 text-fg-faint">
              {t("No page has this tag.")}
            </p>
          ) : (
            <ItemList
              items={pages}
              tree={tree}
              tags={tags}
              showLocation
              label={t("Pages with the tag {{name}}", { name: tag.name })}
            />
          )}
        </div>
      </main>
    </>
  );
}
