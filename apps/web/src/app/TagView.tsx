/** Un tag : les pages qui le portent, et sa gestion (nom, couleur, suppression). */
import { Button } from "@trameo/ui";
import { deleteTag, renameTag, setTagColor } from "@trameo/workspace";
import { Tag, Trash2 } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { CenteredMessage, Header } from "./Header.tsx";
import { ItemList } from "./ItemList.tsx";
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

  // Tag fusionné avec un homonyme : on suit celui qui fait foi.
  useEffect(() => {
    if (tag && tag.id !== tagId) navigate(tagPath(tag.id), { replace: true });
  }, [tag, tagId]);
  useEffect(() => {
    if (tag) setName(tag.name);
  }, [tag]);
  useEffect(() => {
    document.title = `${tag ? `Tag ${tag.name}` : "Tag"} · Trameo`;
  }, [tag]);

  if (!tag || !doc) {
    return (
      <>
        <Header onExpand={onExpand} crumbs={[]} synced={settled} />
        <CenteredMessage>
          {settled ? (
            <>
              <p>Ce tag n'existe pas, ou il a été supprimé.</p>
              <Button onClick={() => navigate("/")}>Retour à l'accueil</Button>
            </>
          ) : (
            <p>Chargement…</p>
          )}
        </CenteredMessage>
      </>
    );
  }

  const pages = tree.tagged(tags.aliases(tag.id));
  const rename = (event?: FormEvent) => {
    event?.preventDefault();
    const result = renameTag(doc, tag.id, name);
    if (result === "taken") setError("Un autre tag porte déjà ce nom.");
    else if (result === "empty") {
      setError(null);
      setName(tag.name);
    } else setError(null);
  };

  return (
    <>
      <Header
        onExpand={onExpand}
        crumbs={[{ id: `tag-${tag.id}`, label: `Tag : ${tag.name}` }]}
        synced={synced}
      />
      <main className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[960px] px-6 pt-16 pb-32 sm:px-12">
          <div className="mb-2 flex items-center gap-2 text-[13px] text-fg-muted">
            <Tag className="size-4" />
            Tag
          </div>
          <div className="mb-4 flex items-center gap-3">
            <TagDot color={tag.color} className="size-4" />
            {canWrite ? (
              <form onSubmit={rename} className="min-w-0 flex-1">
                <input
                  aria-label="Nom du tag"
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
                label="Couleur du tag"
                value={tag.color}
                onChange={(color) => setTagColor(doc, tag.id, color)}
              />
              <div className="ml-auto flex items-center gap-2">
                {confirmDelete ? (
                  <>
                    <span className="text-[13px] text-fg-muted">
                      {pages.length
                        ? `Supprimer ce tag et le retirer de ${pages.length} page${pages.length > 1 ? "s" : ""} ?`
                        : "Supprimer ce tag ?"}
                    </span>
                    <Button
                      size="sm"
                      className="border-danger text-danger"
                      onClick={() => {
                        deleteTag(doc, tag.id);
                        navigate("/");
                      }}
                    >
                      Oui, supprimer
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => setConfirmDelete(false)}>
                      Annuler
                    </Button>
                  </>
                ) : (
                  <Button size="sm" onClick={() => setConfirmDelete(true)}>
                    <Trash2 className="size-3.5" />
                    Supprimer le tag
                  </Button>
                )}
              </div>
            </div>
          )}
          {pages.length === 0 ? (
            <p className="border-t border-border pt-4 text-fg-faint">
              Aucune page ne porte ce tag.
            </p>
          ) : (
            <ItemList
              items={pages}
              tree={tree}
              tags={tags}
              showLocation
              label={`Pages portant le tag ${tag.name}`}
            />
          )}
        </div>
      </main>
    </>
  );
}
