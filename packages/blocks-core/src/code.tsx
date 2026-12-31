/**
 * Code block (ADR 0009, amigne/trameo#1, #21): syntax highlighting, language choice, line
 * numbers, title and a "Copy" button, in tabs above the block.
 *
 * Highlighting goes through lowlight (highlight.js). Each grammar is downloaded the first
 * time a block uses it, then the blocks are highlighted again.
 *
 * A block in the `mermaid` language also shows its diagram (#502, `mermaid.tsx`): the
 * `view` attribute chooses the code, the diagram, or both. A wizard writes its source
 * (#503, `diagram-wizard/`).
 */
import { type Editor, textblockTypeInputRule } from "@tiptap/core";
import CodeBlock, { backtickInputRegex, tildeInputRegex } from "@tiptap/extension-code-block";
import type { Node as PMNode } from "@tiptap/pm/model";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet, type EditorView } from "@tiptap/pm/view";
import { NodeViewContent, type NodeViewProps, NodeViewWrapper } from "@tiptap/react";
import type { BlockDefinition } from "@trameo/editor";
import { nodeView, useEditable } from "@trameo/editor";
import type { LanguageFn } from "highlight.js";
import { createLowlight } from "lowlight";
import { Check, ChevronDown, Code2, Copy, ListOrdered, WandSparkles, Workflow } from "lucide-react";
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { copyText } from "./clipboard.ts";
import { fenceOf } from "./fence.ts";
import { msg, t } from "./i18n.ts";
import {
  DIAGRAM_VIEWS,
  type DiagramView,
  MERMAID,
  MermaidPreview,
  SAMPLE_DIAGRAM,
  viewOf,
} from "./mermaid.tsx";

/** Loaded the first time it opens (#503). */
const DiagramWizard = lazy(() => import("./diagram-wizard/DiagramWizard.tsx"));

/** The editor in which a Mermaid block was just inserted: the wizard opens on it. */
let inserted: Editor | null = null;

type Loader = () => Promise<{ default: LanguageFn }>;

interface Language {
  readonly id: string;
  readonly label: string;
  readonly aliases?: readonly string[];
  readonly load?: Loader;
}

/** Offered languages. Names are highlight.js's, kept in the `language` attribute. */
export const LANGUAGES: readonly Language[] = [
  {
    id: "plaintext",
    get label() {
      return t("Plain text");
    },
    aliases: ["text", "txt", "plain"],
  },
  {
    id: "bash",
    label: "Bash",
    aliases: ["sh", "shell", "zsh"],
    // Richer than the grammar of highlight.js (#21).
    load: () => import("./bash.ts").then((module) => ({ default: module.richBash })),
  },
  { id: "c", label: "C", aliases: ["h"], load: () => import("highlight.js/lib/languages/c") },
  {
    id: "cpp",
    label: "C++",
    aliases: ["c++", "hpp", "cc"],
    load: () => import("highlight.js/lib/languages/cpp"),
  },
  {
    id: "csharp",
    label: "C#",
    aliases: ["cs", "c#"],
    load: () => import("highlight.js/lib/languages/csharp"),
  },
  { id: "css", label: "CSS", load: () => import("highlight.js/lib/languages/css") },
  { id: "dart", label: "Dart", load: () => import("highlight.js/lib/languages/dart") },
  {
    id: "diff",
    label: "Diff",
    aliases: ["patch"],
    load: () => import("highlight.js/lib/languages/diff"),
  },
  {
    id: "dockerfile",
    label: "Dockerfile",
    aliases: ["docker"],
    load: () => import("highlight.js/lib/languages/dockerfile"),
  },
  {
    id: "elixir",
    label: "Elixir",
    aliases: ["ex", "exs"],
    load: () => import("highlight.js/lib/languages/elixir"),
  },
  {
    id: "go",
    label: "Go",
    aliases: ["golang"],
    load: () => import("highlight.js/lib/languages/go"),
  },
  {
    id: "graphql",
    label: "GraphQL",
    aliases: ["gql"],
    load: () => import("highlight.js/lib/languages/graphql"),
  },
  {
    id: "haskell",
    label: "Haskell",
    aliases: ["hs"],
    load: () => import("highlight.js/lib/languages/haskell"),
  },
  {
    id: "xml",
    label: "HTML / XML",
    aliases: ["html", "xhtml", "svg", "vue"],
    load: () => import("highlight.js/lib/languages/xml"),
  },
  {
    id: "ini",
    label: "INI / TOML",
    aliases: ["toml", "conf", "cfg"],
    load: () => import("highlight.js/lib/languages/ini"),
  },
  {
    id: "java",
    label: "Java",
    aliases: ["jsp"],
    load: () => import("highlight.js/lib/languages/java"),
  },
  {
    id: "javascript",
    label: "JavaScript",
    aliases: ["js", "jsx", "mjs", "cjs"],
    load: () => import("highlight.js/lib/languages/javascript"),
  },
  {
    id: "json",
    label: "JSON",
    aliases: ["jsonc", "json5"],
    load: () => import("highlight.js/lib/languages/json"),
  },
  {
    id: "kotlin",
    label: "Kotlin",
    aliases: ["kt", "kts"],
    load: () => import("highlight.js/lib/languages/kotlin"),
  },
  {
    id: "latex",
    label: "LaTeX",
    aliases: ["tex"],
    load: () => import("highlight.js/lib/languages/latex"),
  },
  { id: "lua", label: "Lua", load: () => import("highlight.js/lib/languages/lua") },
  {
    id: "makefile",
    label: "Makefile",
    aliases: ["make", "mk"],
    load: () => import("highlight.js/lib/languages/makefile"),
  },
  {
    id: "markdown",
    label: "Markdown",
    aliases: ["md"],
    load: () => import("highlight.js/lib/languages/markdown"),
  },
  {
    id: "nginx",
    label: "Nginx",
    aliases: ["nginxconf"],
    load: () => import("highlight.js/lib/languages/nginx"),
  },
  {
    id: "objectivec",
    label: "Objective-C",
    aliases: ["objc", "mm"],
    load: () => import("highlight.js/lib/languages/objectivec"),
  },
  {
    id: "perl",
    label: "Perl",
    aliases: ["pl", "pm"],
    load: () => import("highlight.js/lib/languages/perl"),
  },
  { id: "php", label: "PHP", load: () => import("highlight.js/lib/languages/php") },
  {
    id: "powershell",
    label: "PowerShell",
    aliases: ["ps", "ps1", "pwsh"],
    load: () => import("highlight.js/lib/languages/powershell"),
  },
  {
    id: "python",
    label: "Python",
    aliases: ["py", "gyp"],
    load: () => import("highlight.js/lib/languages/python"),
  },
  // Drawn as a diagram (#502), not highlighted.
  { id: MERMAID, label: "Mermaid", aliases: ["mmd"] },
  { id: "r", label: "R", load: () => import("highlight.js/lib/languages/r") },
  {
    id: "ruby",
    label: "Ruby",
    aliases: ["rb", "gemspec"],
    load: () => import("highlight.js/lib/languages/ruby"),
  },
  {
    id: "rust",
    label: "Rust",
    aliases: ["rs"],
    load: () => import("highlight.js/lib/languages/rust"),
  },
  { id: "scala", label: "Scala", load: () => import("highlight.js/lib/languages/scala") },
  {
    id: "scss",
    label: "SCSS",
    aliases: ["sass"],
    load: () => import("highlight.js/lib/languages/scss"),
  },
  {
    id: "sql",
    label: "SQL",
    aliases: ["postgresql", "mysql", "sqlite"],
    load: () => import("highlight.js/lib/languages/sql"),
  },
  { id: "swift", label: "Swift", load: () => import("highlight.js/lib/languages/swift") },
  {
    id: "typescript",
    label: "TypeScript",
    aliases: ["ts", "tsx", "mts", "cts"],
    load: () => import("highlight.js/lib/languages/typescript"),
  },
  {
    id: "yaml",
    label: "YAML",
    aliases: ["yml"],
    load: () => import("highlight.js/lib/languages/yaml"),
  },
];

const byName = new Map<string, Language>();
for (const language of LANGUAGES) {
  byName.set(language.id, language);
  for (const alias of language.aliases ?? []) byName.set(alias, language);
}

/** Language of a `language` attribute (name or alias, ignoring case). */
export function languageOf(value: unknown): Language | null {
  return typeof value === "string" ? (byName.get(value.trim().toLowerCase()) ?? null) : null;
}

const lowlight = createLowlight();
const loading = new Map<string, Promise<void>>();
const highlightKey = new PluginKey<DecorationSet>("trameoCodeHighlight");

/** Loads the grammar if needed; highlights the blocks again once it arrives. */
function ensureLanguage(language: Language, view: EditorView): void {
  if (!language.load || lowlight.registered(language.id) || loading.has(language.id)) return;
  const promise = language
    .load()
    .then((module) => {
      lowlight.register(language.id, module.default);
      if (!view.isDestroyed) view.dispatch(view.state.tr.setMeta(highlightKey, "loaded"));
    })
    .catch((error) => {
      console.warn("no highlighting for this language", error);
    });
  loading.set(language.id, promise);
}

interface HastNode {
  type: string;
  value?: string;
  properties?: { className?: string[] };
  children?: HastNode[];
}

type Span = readonly [from: number, to: number, className: string];

/** Highlighted ranges of a text, relative to the start of the block. */
function spansOf(
  nodes: readonly HastNode[],
  classes: string[] = [],
  out: Span[] = [],
  at = { pos: 0 },
) {
  for (const node of nodes) {
    if (node.type === "text") {
      const length = node.value?.length ?? 0;
      if (classes.length > 0 && length > 0) out.push([at.pos, at.pos + length, classes.join(" ")]);
      at.pos += length;
    } else if (node.children) {
      spansOf(node.children, [...classes, ...(node.properties?.className ?? [])], out, at);
    }
  }
  return out;
}

/**
 * Highlighting is work for the browser of everyone who opens the page: a longer block, and
 * those past the total of the page, are shown without colors.
 */
export const MAX_HIGHLIGHTED = 50_000;
const MAX_HIGHLIGHTED_PAGE = 300_000;

/** Cache per node: an unchanged block (same ProseMirror object) is not highlighted again. */
const cache = new WeakMap<PMNode, { language: string; spans: readonly Span[] }>();

function blockSpans(node: PMNode): readonly Span[] {
  const language = languageOf(node.attrs.language);
  if (!language?.load || !lowlight.registered(language.id)) return [];
  if (node.content.size > MAX_HIGHLIGHTED) return [];
  const cached = cache.get(node);
  if (cached?.language === language.id) return cached.spans;
  let spans: readonly Span[] = [];
  try {
    spans = spansOf(lowlight.highlight(language.id, node.textContent).children as HastNode[]);
  } catch {
    spans = [];
  }
  cache.set(node, { language: language.id, spans });
  return spans;
}

function decorate(doc: PMNode, type: string): DecorationSet {
  const decorations: Decoration[] = [];
  let left = MAX_HIGHLIGHTED_PAGE;
  doc.descendants((node, pos) => {
    if (node.type.name !== type) return true;
    if (node.content.size > left) return false;
    if (node.content.size <= MAX_HIGHLIGHTED) left -= node.content.size;
    for (const [from, to, className] of blockSpans(node)) {
      decorations.push(Decoration.inline(pos + 1 + from, pos + 1 + to, { class: className }));
    }
    return false;
  });
  return DecorationSet.create(doc, decorations);
}

function highlightPlugin(type: string): Plugin<DecorationSet> {
  return new Plugin<DecorationSet>({
    key: highlightKey,
    state: {
      init: (_, state) => decorate(state.doc, type),
      apply: (tr, old) =>
        tr.docChanged || tr.getMeta(highlightKey) ? decorate(tr.doc, type) : old,
    },
    props: {
      decorations: (state) => highlightKey.getState(state),
    },
    view: (view) => {
      const request = () =>
        view.state.doc.descendants((node) => {
          if (node.type.name !== type) return true;
          const language = languageOf(node.attrs.language);
          if (language) ensureLanguage(language, view);
          return false;
        });
      request();
      return {
        update: (_, previous) => {
          if (previous.doc !== view.state.doc) request();
        },
      };
    },
  });
}

function LanguagePicker({
  value,
  disabled,
  onChange,
  onOpenChange,
}: {
  value: unknown;
  disabled: boolean;
  onChange: (id: string) => void;
  onOpenChange?: (open: boolean) => void;
}) {
  const [open, setOpen] = useState(false);
  // biome-ignore lint/correctness/useExhaustiveDependencies: only the open state matters.
  useEffect(() => onOpenChange?.(open), [open]);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const language = languageOf(value);
  const label = language?.label ?? (typeof value === "string" && value ? value : t("Plain text"));
  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return LANGUAGES;
    return LANGUAGES.filter(
      (l) =>
        l.label.toLowerCase().includes(q) ||
        l.id.includes(q) ||
        (l.aliases ?? []).some((a) => a.startsWith(q)),
    );
  }, [query]);

  useEffect(() => {
    if (!open) return;
    const onDown = (event: MouseEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open]);

  const choose = (id: string) => {
    onChange(id);
    setOpen(false);
    setQuery("");
  };

  if (disabled) return <span className="trameo-code-language">{label}</span>;
  return (
    <div className="trameo-code-picker" ref={root}>
      <button
        type="button"
        className="trameo-code-tool trameo-code-language"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={t("Language: {{language}}", { language: label })}
        onClick={() => {
          setOpen((o) => !o);
          setActive(0);
        }}
      >
        {label}
        <ChevronDown size={12} strokeWidth={2} />
      </button>
      {open && (
        <div className="trameo-code-menu">
          <input
            // biome-ignore lint/a11y/noAutofocus: the menu opens so that one types in it at once.
            autoFocus
            className="trameo-code-search"
            placeholder={t("Search a language")}
            aria-label={t("Search a language")}
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setActive(0);
            }}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown") {
                event.preventDefault();
                setActive((i) => Math.min(i + 1, matches.length - 1));
              } else if (event.key === "ArrowUp") {
                event.preventDefault();
                setActive((i) => Math.max(i - 1, 0));
              } else if (event.key === "Enter") {
                event.preventDefault();
                const match = matches[active];
                if (match) choose(match.id);
              } else if (event.key === "Escape") {
                event.preventDefault();
                setOpen(false);
              }
            }}
          />
          <div className="trameo-code-options" role="listbox" aria-label={t("Languages")}>
            {matches.map((l, i) => (
              <div
                key={l.id}
                role="option"
                tabIndex={-1}
                aria-selected={l.id === language?.id}
                data-active={i === active || undefined}
                className="trameo-code-option"
                onMouseDown={(event) => event.preventDefault()}
                onMouseEnter={() => setActive(i)}
                onClick={() => choose(l.id)}
                onKeyDown={() => {}}
              >
                {l.label}
              </div>
            ))}
            {matches.length === 0 && <div className="trameo-code-empty">{t("No language")}</div>}
          </div>
        </div>
      )}
    </div>
  );
}

/** Replaces the text of a code block, only where it differs. */
function replaceText(editor: Editor, pos: number | undefined, text: string): void {
  const node = pos === undefined ? null : editor.state.doc.nodeAt(pos);
  if (pos === undefined || node?.type.name !== "codeBlock") return;
  const old = node.textContent;
  let start = 0;
  while (start < old.length && start < text.length && old[start] === text[start]) start++;
  let end = 0;
  while (
    end < old.length - start &&
    end < text.length - start &&
    old[old.length - 1 - end] === text[text.length - 1 - end]
  ) {
    end++;
  }
  const from = pos + 1 + start;
  const to = pos + 1 + old.length - end;
  const added = text.slice(start, text.length - end);
  editor.view.dispatch(
    added === "" ? editor.state.tr.delete(from, to) : editor.state.tr.insertText(added, from, to),
  );
}

function CodeBlockView({ node, updateAttributes, editor, getPos }: NodeViewProps) {
  const [copied, setCopied] = useState(false);
  // The language menu keeps the tabs shown while it is open (the mouse may leave the block).
  const [menuOpen, setMenuOpen] = useState(false);
  const editable = useEditable(editor);
  const lineNumbers = node.attrs.lineNumbers === true;
  const title =
    typeof node.attrs.title === "string" && node.attrs.title !== "" ? node.attrs.title : null;
  const lines = node.textContent.split("\n").length;
  const language = languageOf(node.attrs.language);
  const view = viewOf(language?.id, node.attrs.view);
  const source = node.textContent;
  const canDraw = editable && view !== null;
  const [wizard, setWizard] = useState(false);
  // Just inserted from the "/" menu: the wizard offers how to start (#503).
  // biome-ignore lint/correctness/useExhaustiveDependencies: once, when the block appears.
  useEffect(() => {
    if (!canDraw || source !== "" || inserted !== editor) return;
    inserted = null;
    setWizard(true);
  }, []);
  /** Closes the wizard; the keyboard goes back to the block, unless a button takes it. */
  const leave = (always = false) => {
    setWizard(false);
    // Once the window has given the focus back.
    window.setTimeout(() => {
      const pos = getPos();
      if (editor.isDestroyed || pos === undefined) return;
      const lost = !document.activeElement || document.activeElement === document.body;
      const block = editor.state.doc.nodeAt(pos);
      if (always || lost) editor.commands.focus(pos + 1 + (block?.content.size ?? 0));
    });
  };
  const write = (text: string) => {
    replaceText(editor, getPos(), text);
    leave();
  };

  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 2000);
    return () => window.clearTimeout(timer);
  }, [copied]);

  return (
    <NodeViewWrapper
      className="trameo-code"
      data-line-numbers={lineNumbers || undefined}
      data-has-title={title !== null || undefined}
      data-menu-open={menuOpen || undefined}
      data-view={view ?? undefined}
    >
      {/* Tabs above the block (#21): the title on the left, always shown once set; the
          settings on the right, shown while the pointer is on the block or a tab. */}
      {(editable || title !== null) && (
        <div className="trameo-code-tab trameo-code-tab-title" contentEditable={false}>
          {editable ? (
            <input
              className="trameo-code-title"
              value={title ?? ""}
              size={Math.max(18, (title ?? "").length + 1)}
              placeholder={t("Title (optional)")}
              aria-label={t("Code block title")}
              onChange={(event) =>
                updateAttributes({ title: event.target.value === "" ? null : event.target.value })
              }
            />
          ) : (
            <span className="trameo-code-title">{title}</span>
          )}
        </div>
      )}
      <div
        className="trameo-code-tab trameo-code-tab-tools"
        contentEditable={false}
        role="toolbar"
        aria-label={t("Code block settings")}
      >
        <LanguagePicker
          value={node.attrs.language}
          disabled={!editable}
          onOpenChange={setMenuOpen}
          onChange={(id) => updateAttributes({ language: id === "plaintext" ? null : id })}
        />
        {view !== null && (
          <fieldset className="trameo-code-views" aria-label={t("Show")}>
            {DIAGRAM_VIEWS.map((choice) => (
              <button
                key={choice}
                type="button"
                className="trameo-code-tool"
                aria-pressed={view === choice}
                onClick={() => updateAttributes({ view: choice })}
                disabled={!editable}
              >
                {VIEW_LABELS[choice]()}
              </button>
            ))}
          </fieldset>
        )}
        {canDraw && (
          <button
            type="button"
            className="trameo-code-tool"
            aria-haspopup="dialog"
            aria-label={t("Diagram wizard")}
            title={t("Diagram wizard")}
            onClick={() => setWizard(true)}
          >
            <WandSparkles size={14} strokeWidth={2} />
          </button>
        )}
        {editable && view !== "diagram" && (
          <button
            type="button"
            className="trameo-code-tool"
            aria-pressed={lineNumbers}
            aria-label={t("Line numbers")}
            title={lineNumbers ? t("Hide line numbers") : t("Show line numbers")}
            onClick={() => updateAttributes({ lineNumbers: !lineNumbers })}
          >
            <ListOrdered size={14} strokeWidth={2} />
          </button>
        )}
        <button
          type="button"
          className="trameo-code-tool"
          aria-label={copied ? t("Code copied") : t("Copy the code")}
          title={t("Copy the code")}
          onClick={async () => setCopied(await copyText(node.textContent))}
        >
          {copied ? <Check size={14} strokeWidth={2} /> : <Copy size={14} strokeWidth={2} />}
          <span aria-live="polite">{copied ? t("Copied") : ""}</span>
        </button>
      </div>
      {(view === "diagram" || view === "both") &&
        (canDraw && source.trim() === "" ? (
          <div className="trameo-mermaid" contentEditable={false}>
            <button
              type="button"
              className="trameo-mermaid-start"
              aria-haspopup="dialog"
              onClick={() => setWizard(true)}
            >
              <WandSparkles size={14} strokeWidth={2} aria-hidden />
              {t("Make the diagram with the wizard")}
            </button>
          </div>
        ) : (
          <MermaidPreview source={source} />
        ))}
      {canDraw && wizard && (
        <Suspense fallback={null}>
          <DiagramWizard
            source={source}
            onSave={write}
            onExample={() => write(SAMPLE_DIAGRAM)}
            onWrite={() => {
              if (view === "diagram") updateAttributes({ view: "both" });
              leave(true);
            }}
            onClose={() => leave()}
          />
        </Suspense>
      )}
      <div className="trameo-code-body" hidden={view === "diagram"}>
        {lineNumbers && (
          <div className="trameo-code-gutter" aria-hidden contentEditable={false}>
            {Array.from({ length: lines }, (_, i) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: a line number is its position.
              <span key={i}>{i + 1}</span>
            ))}
          </div>
        )}
        <pre spellCheck={false}>
          <NodeViewContent<"code">
            as="code"
            className={`hljs${language?.load ? ` language-${language.id}` : ""}`}
          />
        </pre>
      </div>
    </NodeViewWrapper>
  );
}

const VIEW_LABELS: Record<DiagramView, () => string> = {
  code: () => t("Code"),
  diagram: () => t("Diagram"),
  both: () => t("Both"),
};

/** Attributes of a code block created in the editor. */
const NEW_BLOCK = { lineNumbers: true } as const;

const TrameoCodeBlock = CodeBlock.extend({
  addAttributes() {
    return {
      ...this.parent?.(),
      lineNumbers: {
        default: false,
        parseHTML: (element) => element.hasAttribute("data-line-numbers"),
        renderHTML: (attributes) =>
          attributes.lineNumbers === true ? { "data-line-numbers": "" } : {},
      },
      title: {
        default: null,
        parseHTML: (element) => element.getAttribute("data-title"),
        renderHTML: (attributes) =>
          typeof attributes.title === "string" ? { "data-title": attributes.title } : {},
      },
      // Mermaid blocks (#502): `code`, `diagram` or `both`; null shows both.
      view: {
        default: null,
        parseHTML: (element) => element.getAttribute("data-view"),
        renderHTML: (attributes) =>
          typeof attributes.view === "string" ? { "data-view": attributes.view } : {},
      },
    };
  },
  // New blocks show line numbers (#21). The attribute keeps `false` as default: blocks
  // written without it (imports, older blocks) keep their look.
  addCommands() {
    return {
      setCodeBlock:
        (attributes) =>
        ({ commands }) =>
          commands.setNode(this.name, { ...NEW_BLOCK, ...attributes }),
      toggleCodeBlock:
        (attributes) =>
        ({ commands }) =>
          commands.toggleNode(this.name, "paragraph", { ...NEW_BLOCK, ...attributes }),
    };
  },
  addInputRules() {
    return [backtickInputRegex, tildeInputRegex].map((find) =>
      textblockTypeInputRule({
        find,
        type: this.type,
        getAttributes: (match) => ({ ...NEW_BLOCK, language: match[1] }),
      }),
    );
  },
  addNodeView() {
    return nodeView(CodeBlockView);
  },
  addProseMirrorPlugins() {
    return [...(this.parent?.() ?? []), highlightPlugin(this.name)];
  },
});

function attr<T>(
  node: { attrs?: Readonly<Record<string, unknown>> },
  name: string,
  fallback: T,
): T {
  const value = node.attrs?.[name];
  return value === undefined || value === null ? fallback : (value as T);
}

export const codeBlock: BlockDefinition = {
  type: "codeBlock",
  version: 2,
  extensions: [TrameoCodeBlock],
  toMarkdown: (node, ctx) => {
    const code = ctx.text(node);
    const fence = fenceOf(code);
    const language = String(attr(node, "language", ""));
    const title = attr<unknown>(node, "title", null);
    const info =
      typeof title === "string" && title !== ""
        ? `${language || "text"} title="${title.replace(/["\\]/g, "\\$&").replace(/\n/g, " ")}"`
        : language;
    return `${fence}${info}\n${code}\n${fence}`;
  },
  slash: [
    {
      id: "code",
      command: "code",
      title: msg("Code"),
      description: msg("Highlighted code block"),
      keywords: ["code", msg("program"), "pre", "snippet"],
      icon: Code2,
      group: msg("Other blocks"),
      run: (editor, range) => editor.chain().focus().deleteRange(range).setCodeBlock().run(),
    },
    {
      id: "mermaid",
      command: "mermaid",
      title: msg("Mermaid diagram"),
      description: msg("Diagram drawn from its Mermaid source"),
      keywords: ["mermaid", msg("diagram"), msg("flowchart"), msg("chart"), "gantt", "uml"],
      icon: Workflow,
      group: msg("Other blocks"),
      run: (editor, range) => {
        inserted = editor;
        return editor
          .chain()
          .focus()
          .deleteRange(range)
          .setCodeBlock({ ...NEW_BLOCK, language: MERMAID, view: "both" } as { language: string })
          .run();
      },
    },
  ],
};
