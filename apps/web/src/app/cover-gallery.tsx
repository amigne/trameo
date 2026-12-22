/**
 * Gallery of covers (#29): the colors, gradients and photos shipped with Trameo, and the
 * images the pages of the workspace already use (reused as they are, nothing uploaded).
 */

import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import type { FileHost } from "@trameo/editor";
import { Button, cn, Input } from "@trameo/ui";
import { DEFAULT_COVER_POSITION, type PageCover } from "@trameo/workspace";
import { useState } from "react";
import { api } from "./api.ts";
import { t } from "./i18n.ts";

const PAGE = 24;

/** Address of a cover shipped with Trameo. */
export function galleryCoverSrc(name: string): string {
  return `/api/v1/covers/gallery/${encodeURIComponent(name)}.jpg`;
}

function galleryLabel(name: string): string {
  const labels: Record<string, string> = {
    "color-red": t("Red"),
    "color-orange": t("Orange"),
    "color-yellow": t("Yellow"),
    "color-green": t("Green"),
    "color-blue": t("Blue"),
    "color-purple": t("Purple"),
    "color-grey": t("Grey"),
    "gradient-sunrise": t("Sunrise"),
    "gradient-peach": t("Peach"),
    "gradient-lavender": t("Lavender"),
    "gradient-mint": t("Mint"),
    "gradient-ocean": t("Ocean"),
    "gradient-forest": t("Forest"),
    "gradient-dusk": t("Dusk"),
    "gradient-night": t("Night"),
    "photo-mountains": t("Mountains"),
    "photo-sea-cliffs": t("Sea cliffs"),
    "photo-forest": t("Forest path"),
    "photo-dunes": t("Dunes"),
    "photo-cosmic-cliffs": t("Cosmic cliffs"),
    "photo-autumn-leaves": t("Autumn leaves"),
    "photo-rapeseed-field": t("Rapeseed field"),
    "photo-clouds": t("Clouds"),
    "photo-great-wave": t("The Great Wave"),
    "photo-red-fuji": t("Red Fuji"),
  };
  return labels[name] ?? name;
}

function Thumb({
  src,
  label,
  title,
  onPick,
}: {
  src: string;
  label: string;
  title?: string | undefined;
  onPick: () => void;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={title ?? label}
      onClick={onPick}
      className="overflow-hidden rounded-md border border-border outline-none hover:border-accent focus-visible:ring-2 focus-visible:ring-accent"
    >
      <img src={src} alt="" loading="lazy" className="h-12 w-full object-cover" />
    </button>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-1.5" aria-label={title}>
      <h3 className="text-[12px] font-medium text-fg-muted">{title}</h3>
      {children}
    </section>
  );
}

export function CoverGallery({
  workspaceId,
  files,
  onPick,
}: {
  workspaceId: string | null;
  files: FileHost | null;
  onPick: (cover: PageCover) => void;
}) {
  const [search, setSearch] = useState("");
  const gallery = useQuery({
    queryKey: ["covers", "gallery"],
    staleTime: Number.POSITIVE_INFINITY,
    queryFn: async () => (await api.GET("/api/v1/covers/gallery")).data ?? [],
  });
  const query = search.trim();
  const images = useInfiniteQuery({
    queryKey: ["covers", "images", workspaceId, query],
    enabled: workspaceId !== null,
    initialPageParam: 0,
    queryFn: async ({ pageParam }) =>
      (
        await api.GET("/api/v1/workspaces/{workspace_id}/images", {
          params: {
            path: { workspace_id: workspaceId ?? "" },
            query: { q: query, offset: pageParam, limit: PAGE },
          },
        })
      ).data ?? [],
    getNextPageParam: (last, pages) =>
      last.length < PAGE ? undefined : pages.reduce((sum, page) => sum + page.length, 0),
  });
  const pick = (gallery: string) =>
    onPick({ fileId: null, name: null, url: null, gallery, position: DEFAULT_COVER_POSITION });
  const shipped = gallery.data ?? [];
  const found = (images.data?.pages ?? []).flat();

  return (
    <div className="flex max-h-[min(28rem,70vh)] min-h-0 flex-col gap-3 overflow-y-auto p-1">
      <Section title={t("Colors and gradients")}>
        <div className="grid grid-cols-5 gap-1.5">
          {shipped
            .filter((c) => c.kind !== "photo")
            .map((c) => (
              <Thumb
                key={c.name}
                src={galleryCoverSrc(c.name)}
                label={galleryLabel(c.name)}
                onPick={() => pick(c.name)}
              />
            ))}
        </div>
      </Section>
      <Section title={t("Photos")}>
        <div className="grid grid-cols-3 gap-1.5">
          {shipped
            .filter((c) => c.kind === "photo")
            .map((c) => (
              <Thumb
                key={c.name}
                src={galleryCoverSrc(c.name)}
                label={galleryLabel(c.name)}
                title={c.credit ? `${galleryLabel(c.name)} · ${c.credit}` : undefined}
                onPick={() => pick(c.name)}
              />
            ))}
        </div>
      </Section>
      {workspaceId && (
        <Section title={t("Images of this workspace")}>
          <Input
            aria-label={t("Search the images")}
            placeholder={t("Search the images")}
            className="h-8 text-[13px]"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
          {images.isSuccess && found.length === 0 ? (
            <p className="text-[12px] text-fg-faint">
              {query ? t("No image with this name.") : t("No image in this workspace yet.")}
            </p>
          ) : (
            <div className={cn("grid grid-cols-3 gap-1.5", images.isFetching && "opacity-70")}>
              {found.map((image) => (
                <Thumb
                  key={image.id}
                  src={files ? files.url(image.id) : `/api/v1/files/${image.id}`}
                  label={image.name}
                  onPick={() =>
                    onPick({
                      fileId: image.id,
                      name: image.name,
                      url: null,
                      gallery: null,
                      position: DEFAULT_COVER_POSITION,
                    })
                  }
                />
              ))}
            </div>
          )}
          {images.hasNextPage && (
            <Button
              size="sm"
              variant="ghost"
              disabled={images.isFetchingNextPage}
              onClick={() => void images.fetchNextPage()}
            >
              {t("Show more images")}
            </Button>
          )}
        </Section>
      )}
    </div>
  );
}
