/**
 * Icon picker of pages and folders (#16): an emoji, a native icon with a color
 * (ADR 0011), or an image (#22). The emoji list is loaded on first use; the skin tone is an account
 * preference, recently used icons are remembered on this device.
 */
import { useQueryClient } from "@tanstack/react-query";
import {
  ICON_COLORS,
  type IconColor,
  IconGlyph,
  iconColor,
  NATIVE_ICONS,
  nativeIcon,
  parseIcon,
  useIconFiles,
} from "@trameo/editor";
import { type Language, languageOf, useFormats } from "@trameo/i18n";
import { cn } from "@trameo/ui";
import { Trash2 } from "lucide-react";
import { type KeyboardEvent, useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api.ts";
import EMOJI_EN from "./emoji/en.json?url";
import EMOJI_FR from "./emoji/fr.json?url";
import { ImageIconPanel } from "./IconImage.tsx";
import { t } from "./i18n.ts";
import { fold, matches, rank } from "./icon-search.ts";
import { type User, useUser } from "./session.tsx";

/** Emoji list of one locale (built by `scripts/emoji-data.mjs`). */
interface EmojiData {
  groups: { id: number; key: string; label: string }[];
  /** [emoji, label, keywords joined by "|", group, skins (5 tones)?] */
  emojis: [string, string, string, number, string[]?][];
}

interface Emoji {
  emoji: string;
  label: string;
  search: string;
  group: number;
  skins: string[] | null;
}

type EmojiList = { groups: EmojiData["groups"]; emojis: Emoji[] };

/** The emoji names and groups of each interface language (#555). */
const EMOJI_URLS: Record<Language, string> = { en: EMOJI_EN, fr: EMOJI_FR };
const emojiLists = new Map<Language, Promise<EmojiList>>();

function loadEmojis(language: Language): Promise<EmojiList> {
  // A static file rather than a module: fetched once, kept by the browser cache.
  const known = emojiLists.get(language);
  if (known) return known;
  const loading = fetch(EMOJI_URLS[language])
    .then((response) => {
      if (!response.ok) throw new Error(`emoji list: ${response.status}`);
      return response.json() as Promise<EmojiData>;
    })
    .then((data) => ({
      groups: data.groups,
      emojis: data.emojis.map(([emoji, label, keywords, group, skins]) => ({
        emoji,
        label,
        search: fold(`${label}|${keywords}`),
        group,
        skins: skins ?? null,
      })),
    }));
  emojiLists.set(language, loading);
  // Offline or failed download: the next opening tries again.
  loading.catch(() => emojiLists.delete(language));
  return loading;
}

const RECENT_KEY = "trameo.icons.recent";
const MAX_RECENT = 24;

function readRecent(): string[] {
  try {
    const raw = JSON.parse(window.localStorage.getItem(RECENT_KEY) ?? "[]");
    return Array.isArray(raw) ? raw.filter((v): v is string => typeof v === "string") : [];
  } catch {
    return [];
  }
}

function remember(icon: string) {
  try {
    const next = [icon, ...readRecent().filter((v) => v !== icon)].slice(0, MAX_RECENT);
    window.localStorage.setItem(RECENT_KEY, JSON.stringify(next));
  } catch {
    // Storage unavailable (private mode): the list is only a convenience.
  }
}

const SKIN_TONES = ["✋", "✋🏻", "✋🏼", "✋🏽", "✋🏾", "✋🏿"];
/** Read at render: in the current language. */
const skinLabel = (tone: number) =>
  [
    t("Default"),
    t("Light skin"),
    t("Medium-light skin"),
    t("Medium skin"),
    t("Medium-dark skin"),
    t("Dark skin"),
  ][tone] ?? "";

const COLOR_LABEL: Record<IconColor, string> = {
  get gray() {
    return t("Gray");
  },
  get lightgray() {
    return t("Light gray");
  },
  get brown() {
    return t("Brown");
  },
  get orange() {
    return t("Orange");
  },
  get yellow() {
    return t("Yellow");
  },
  get green() {
    return t("Green");
  },
  get blue() {
    return t("Blue");
  },
  get purple() {
    return t("Purple");
  },
  get pink() {
    return t("Pink");
  },
  get red() {
    return t("Red");
  },
};

/** Skin tone saved in the account (shown at once, confirmed by the server). */
function useSkinTone(): [number, (tone: number) => void] {
  const user = useUser();
  const queryClient = useQueryClient();
  const tone = user.preferences?.emoji_skin_tone ?? 0;
  const set = (next: number) => {
    type SessionData = { user: User | null; setup_required: boolean };
    const previous = queryClient.getQueryData<SessionData>(["session"]);
    if (previous?.user) {
      queryClient.setQueryData<SessionData>(["session"], {
        ...previous,
        user: {
          ...previous.user,
          preferences: { ...previous.user.preferences, emoji_skin_tone: next },
        },
      });
    }
    void api
      .PATCH("/api/v1/me", { body: { preferences: { emoji_skin_tone: next } } })
      .then(({ error }) => {
        if (error) void queryClient.invalidateQueries({ queryKey: ["session"] });
      });
  };
  return [tone, set];
}

type Tab = "emoji" | "icons" | "image";
const COLUMNS = 9;

export function IconPicker({
  value,
  onChange,
}: {
  value: string | null;
  /** The new icon, or null to remove it. */
  onChange: (icon: string | null) => void;
}) {
  const current = parseIcon(value);
  const files = useIconFiles();
  const [tab, setTab] = useState<Tab>(
    current?.kind === "native" ? "icons" : current?.kind === "file" ? "image" : "emoji",
  );
  const [query, setQuery] = useState("");
  const [color, setColor] = useState<IconColor>(
    current?.kind === "native" ? current.color : "gray",
  );
  const [tone, setTone] = useSkinTone();
  const [tonesOpen, setTonesOpen] = useState(false);
  const language = languageOf(useFormats().locale);
  const [data, setData] = useState<EmojiList | null>(null);
  const [failed, setFailed] = useState(false);
  const [recent] = useState(readRecent);
  const grid = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let alive = true;
    setFailed(false);
    loadEmojis(language).then(
      (loaded) => alive && setData(loaded),
      () => alive && setFailed(true),
    );
    return () => {
      alive = false;
    };
  }, [language]);

  const pick = (icon: string) => {
    remember(icon);
    onChange(icon);
  };
  const withTone = (e: Emoji) => (tone > 0 && e.skins ? (e.skins[tone - 1] ?? e.emoji) : e.emoji);

  const emojiSections = useMemo(() => {
    if (!data) return [];
    if (query.trim()) {
      const found = data.emojis
        .filter((e) => matches(e.search, query))
        .map((e, index) => ({ e, index, rank: rank(fold(e.label), query) }))
        .sort((x, y) => x.rank - y.rank || x.index - y.index)
        .map(({ e }) => e);
      return [{ key: "results", label: t("Results"), items: found }];
    }
    // Recent emojis may carry a skin tone: they are found through any of their skins.
    const byEmoji = new Map(
      data.emojis.flatMap((e) => [e.emoji, ...(e.skins ?? [])].map((v) => [v, e] as const)),
    );
    const recentEmojis = [
      ...new Set(recent.map((icon) => byEmoji.get(icon)).filter((e) => e !== undefined)),
    ];
    return [
      ...(recentEmojis.length > 0
        ? [{ key: "recent", label: t("Recent"), items: recentEmojis }]
        : []),
      ...data.groups.map((g) => ({
        key: g.key,
        label: g.label,
        items: data.emojis.filter((e) => e.group === g.id),
      })),
    ];
  }, [data, query, recent]);

  const iconNames = useMemo(() => {
    const names = Object.keys(NATIVE_ICONS);
    const words = fold(query).split(/\s+/).filter(Boolean);
    return words.length === 0
      ? names
      : names.filter((name) => words.every((w) => name.includes(w)));
  }, [query]);

  /** Arrow keys move between the buttons of the grid. */
  const onGridKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const moves: Record<string, number> = {
      ArrowLeft: -1,
      ArrowRight: 1,
      ArrowUp: -COLUMNS,
      ArrowDown: COLUMNS,
    };
    const step = moves[event.key];
    if (step === undefined || !grid.current) return;
    const buttons = [
      ...grid.current.querySelectorAll<HTMLButtonElement>("button[data-icon-choice]"),
    ];
    const at = buttons.indexOf(document.activeElement as HTMLButtonElement);
    if (at < 0) return;
    event.preventDefault();
    buttons[Math.max(0, Math.min(buttons.length - 1, at + step))]?.focus();
  };

  /** Enter in the search field takes the first result. */
  const onSearchKey = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      grid.current?.querySelector<HTMLButtonElement>("button[data-icon-choice]")?.focus();
    }
    if (event.key !== "Enter" || !query.trim()) return;
    event.preventDefault();
    if (tab === "emoji") {
      const first = emojiSections[0]?.items[0];
      if (first) pick(withTone(first));
    } else {
      const first = iconNames[0];
      if (first) pick(nativeIcon(first, color));
    }
  };

  const tabButton = (id: Tab, label: string) => (
    <button
      type="button"
      role="tab"
      aria-selected={tab === id}
      onClick={() => {
        setTab(id);
        setQuery("");
      }}
      className={cn(
        "rounded px-2 py-1 text-[13px]",
        tab === id ? "bg-bg-active font-medium text-fg" : "text-fg-muted hover:bg-bg-hover",
      )}
    >
      {label}
    </button>
  );

  return (
    <div className="flex w-[22rem] max-w-[calc(100vw-2rem)] flex-col gap-2" data-icon-picker>
      <div className="flex items-center gap-1">
        <div role="tablist" aria-label={t("Icon type")} className="flex gap-1">
          {tabButton("emoji", t("Emojis"))}
          {tabButton("icons", t("Icons"))}
          {files && tabButton("image", t("Image"))}
        </div>
        {value && (
          <button
            type="button"
            onClick={() => onChange(null)}
            className="ml-auto flex items-center gap-1 rounded px-2 py-1 text-[13px] text-fg-muted hover:bg-bg-hover hover:text-fg"
          >
            <Trash2 className="size-3.5" />
            {t("Remove")}
          </button>
        )}
      </div>
      {tab !== "image" && (
        <div className="flex items-center gap-1">
          <input
            // biome-ignore lint/a11y/noAutofocus: the picker opens to search right away
            autoFocus
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={onSearchKey}
            placeholder={
              tab === "emoji" ? t("Search an emoji") : t("Search an icon (English names)")
            }
            aria-label={tab === "emoji" ? t("Search an emoji") : t("Search an icon")}
            className="h-8 min-w-0 flex-1 rounded-md border border-border bg-bg px-2 text-[13px] outline-none focus:border-accent"
          />
          {tab === "emoji" ? (
            <div className="relative">
              <button
                type="button"
                aria-label={t("Skin tone: {{tone}}", { tone: skinLabel(tone) })}
                aria-expanded={tonesOpen}
                onClick={() => setTonesOpen((open) => !open)}
                className="grid size-8 place-items-center rounded-md text-[18px] hover:bg-bg-hover"
              >
                {SKIN_TONES[tone]}
              </button>
              {tonesOpen && (
                <div
                  role="radiogroup"
                  aria-label={t("Skin tone")}
                  className="absolute top-9 right-0 z-10 flex gap-0.5 rounded-md border border-border bg-bg p-1 shadow-pop"
                >
                  {SKIN_TONES.map((hand, index) => (
                    // biome-ignore lint/a11y/useSemanticElements: compact tone picker.
                    <button
                      // biome-ignore lint/suspicious/noArrayIndexKey: fixed list, the index is the tone
                      key={index}
                      type="button"
                      role="radio"
                      aria-checked={tone === index}
                      aria-label={skinLabel(index)}
                      title={skinLabel(index)}
                      onClick={() => {
                        setTone(index);
                        setTonesOpen(false);
                      }}
                      className={cn(
                        "grid size-7 place-items-center rounded text-[18px] hover:bg-bg-hover",
                        tone === index && "bg-bg-active",
                      )}
                    >
                      {hand}
                    </button>
                  ))}
                </div>
              )}
            </div>
          ) : null}
        </div>
      )}
      {tab === "icons" && (
        <div role="radiogroup" aria-label={t("Icon color")} className="flex flex-wrap gap-1">
          {ICON_COLORS.map((c) => (
            // biome-ignore lint/a11y/useSemanticElements: compact color picker.
            <button
              key={c}
              type="button"
              role="radio"
              aria-checked={color === c}
              aria-label={COLOR_LABEL[c]}
              title={COLOR_LABEL[c]}
              onClick={() => setColor(c)}
              className={cn(
                "grid size-6 place-items-center rounded-full border",
                color === c ? "border-fg" : "border-transparent",
              )}
            >
              <span className="size-4 rounded-full" style={{ background: iconColor(c) }} />
            </button>
          ))}
        </div>
      )}
      <div
        ref={grid}
        onKeyDown={onGridKey}
        role="tabpanel"
        aria-label={tab === "emoji" ? t("Emojis") : tab === "icons" ? t("Icons") : t("Image")}
        className="h-72 overflow-y-auto pr-1"
      >
        {tab === "image" ? (
          <ImageIconPanel value={value} onPick={pick} />
        ) : tab === "emoji" ? (
          data === null ? (
            <p className="p-2 text-fg-faint">
              {failed ? t("The emojis could not be loaded.") : t("Loading…")}
            </p>
          ) : emojiSections.every((s) => s.items.length === 0) ? (
            <p className="p-2 text-fg-faint">{t("No emoji found.")}</p>
          ) : (
            emojiSections.map((section) => (
              <section key={section.key} aria-label={section.label}>
                <h3 className="sticky top-0 bg-bg px-1 pt-1 pb-0.5 text-[11px] font-medium text-fg-faint uppercase">
                  {section.label}
                </h3>
                <div className="grid grid-cols-9">
                  {section.items.map((e) => {
                    const shown = withTone(e);
                    return (
                      <button
                        key={`${section.key}:${e.emoji}`}
                        type="button"
                        data-icon-choice
                        aria-label={e.label}
                        title={e.label}
                        onClick={() => pick(shown)}
                        className={cn(
                          "grid aspect-square place-items-center rounded text-[22px] leading-none hover:bg-bg-hover focus-visible:bg-bg-hover focus-visible:outline-none",
                          value === shown && "bg-bg-active",
                        )}
                      >
                        {shown}
                      </button>
                    );
                  })}
                </div>
              </section>
            ))
          )
        ) : iconNames.length === 0 ? (
          <p className="p-2 text-fg-faint">{t("No icon found.")}</p>
        ) : (
          <div className="grid grid-cols-9">
            {iconNames.map((name) => {
              const icon = nativeIcon(name, color);
              return (
                <button
                  key={name}
                  type="button"
                  data-icon-choice
                  aria-label={name}
                  title={name}
                  onClick={() => pick(icon)}
                  className={cn(
                    "grid aspect-square place-items-center rounded hover:bg-bg-hover focus-visible:bg-bg-hover focus-visible:outline-none",
                    current?.kind === "native" && current.name === name && "bg-bg-active",
                  )}
                >
                  <IconGlyph icon={icon} size={18} />
                </button>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
