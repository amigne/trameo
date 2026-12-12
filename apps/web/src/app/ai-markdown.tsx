/**
 * The Markdown of the assistant's answers, rendered as React elements: never as HTML, so
 * an answer cannot inject markup. Covers what a chat answer uses: paragraphs, headings,
 * lists, quotes, code blocks, rules, tables, and bold, italic, code and links inline.
 */
import type { ReactNode } from "react";
import { DATABASE_FENCE, DatabaseSummary } from "./ai-database-summary.tsx";

export type MdBlock =
  | { kind: "heading"; level: number; text: string }
  | { kind: "paragraph"; text: string }
  | { kind: "list"; ordered: boolean; items: string[] }
  | { kind: "quote"; text: string }
  | { kind: "code"; lang: string; text: string }
  | { kind: "rule" }
  | { kind: "table"; head: string[]; rows: string[][] };

const LIST_ITEM = /^\s*(?:[-*+]|(\d+)[.)])\s+(.*)$/;
/** A task of a list: `[ ] text` or `[x] text`. */
const TASK = /^\[([ xX])\]\s+(.*)$/;

function cells(line: string): string[] {
  return line
    .trim()
    .replace(/^\||\|$/g, "")
    .split("|")
    .map((cell) => cell.trim());
}

/** The blocks of a Markdown text; an unfinished code block (still streaming) is kept. */
export function parseBlocks(source: string): MdBlock[] {
  const lines = source.replace(/\r\n?/g, "\n").split("\n");
  const blocks: MdBlock[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i] ?? "";
    if (!line.trim()) {
      i++;
      continue;
    }
    const fence = /^\s*(```|~~~)\s*([\w+-]*)/.exec(line);
    if (fence) {
      const body: string[] = [];
      i++;
      while (i < lines.length && !(lines[i] ?? "").trim().startsWith(fence[1] ?? "```")) {
        body.push(lines[i] ?? "");
        i++;
      }
      i++;
      blocks.push({ kind: "code", lang: fence[2] ?? "", text: body.join("\n") });
      continue;
    }
    const heading = /^(#{1,6})\s+(.*)$/.exec(line);
    if (heading) {
      blocks.push({ kind: "heading", level: heading[1]?.length ?? 1, text: heading[2] ?? "" });
      i++;
      continue;
    }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
      blocks.push({ kind: "rule" });
      i++;
      continue;
    }
    if (line.trim().startsWith("|") && /^\s*\|?[\s:|-]+\|?\s*$/.test(lines[i + 1] ?? "")) {
      const head = cells(line);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length && (lines[i] ?? "").trim().startsWith("|")) {
        rows.push(cells(lines[i] ?? ""));
        i++;
      }
      blocks.push({ kind: "table", head, rows });
      continue;
    }
    if (line.trimStart().startsWith(">")) {
      const body: string[] = [];
      while (i < lines.length && (lines[i] ?? "").trimStart().startsWith(">")) {
        body.push((lines[i] ?? "").trimStart().replace(/^>\s?/, ""));
        i++;
      }
      blocks.push({ kind: "quote", text: body.join("\n") });
      continue;
    }
    const item = LIST_ITEM.exec(line);
    if (item) {
      const ordered = item[1] !== undefined;
      const items: string[] = [];
      while (i < lines.length) {
        const current = LIST_ITEM.exec(lines[i] ?? "");
        if (current && (current[1] !== undefined) === ordered) {
          items.push(current[2] ?? "");
        } else if ((lines[i] ?? "").startsWith("  ") && items.length > 0) {
          items[items.length - 1] += ` ${(lines[i] ?? "").trim()}`;
        } else {
          break;
        }
        i++;
      }
      blocks.push({ kind: "list", ordered, items });
      continue;
    }
    const body: string[] = [];
    while (
      i < lines.length &&
      (lines[i] ?? "").trim() &&
      !/^(#{1,6}\s|\s*(```|~~~)|\s*>)/.test(lines[i] ?? "") &&
      !LIST_ITEM.test(lines[i] ?? "")
    ) {
      body.push(lines[i] ?? "");
      i++;
    }
    blocks.push({ kind: "paragraph", text: body.join("\n") });
  }
  return blocks;
}

const INLINE =
  /(`[^`]+`)|(\*\*[^*]+\*\*|__[^_]+__)|(\*[^*\s][^*]*\*|_[^_\s][^_]*_)|(\[[^\]]+\]\([^)\s]+\))/;

const PAGE_LINK = /^page:([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/i;

/** The page a `page:<id>` link of the assistant points to (ADR 0033), or null. */
export function pageLinkTarget(href: string): string | null {
  return PAGE_LINK.exec(href.trim())?.[1]?.toLowerCase() ?? null;
}

/** Only web and mail links are followed, and the assistant's links to pages. */
export function safeHref(href: string): string | null {
  try {
    const url = new URL(href, window.location.origin);
    return ["http:", "https:", "mailto:"].includes(url.protocol) ? url.href : null;
  } catch {
    return null;
  }
}

export function renderInline(text: string, key = "i"): ReactNode[] {
  const out: ReactNode[] = [];
  let rest = text;
  let n = 0;
  while (rest) {
    const match = INLINE.exec(rest);
    if (!match) {
      out.push(rest);
      break;
    }
    if (match.index > 0) out.push(rest.slice(0, match.index));
    const [whole, code, strong, em, link] = match;
    const k = `${key}-${n++}`;
    if (code) {
      out.push(
        <code key={k} className="rounded bg-bg-hover px-1 font-mono text-[12px]">
          {code.slice(1, -1)}
        </code>,
      );
    } else if (strong) {
      out.push(<strong key={k}>{renderInline(strong.slice(2, -2), k)}</strong>);
    } else if (em) {
      out.push(<em key={k}>{renderInline(em.slice(1, -1), k)}</em>);
    } else if (link) {
      const [, label = "", href = ""] = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(link) ?? [];
      const page = pageLinkTarget(href);
      const safe = page ? null : safeHref(href);
      out.push(
        page ? (
          <a
            key={k}
            href={`/p/${page}`}
            onClick={(event) => {
              if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return;
              event.preventDefault();
              // Loaded when needed: the router listens to the window as soon as it is imported.
              void import("./navigation.ts").then((router) => router.navigateToPage(page));
            }}
            className="text-accent underline"
          >
            {label}
          </a>
        ) : safe ? (
          <a
            key={k}
            href={safe}
            target="_blank"
            rel="noopener noreferrer"
            className="text-accent underline"
          >
            {label}
          </a>
        ) : (
          label
        ),
      );
    }
    rest = rest.slice(match.index + whole.length);
  }
  return out;
}

function lines(text: string, key: string): ReactNode[] {
  return text.split("\n").flatMap((line, index) => {
    const parts = renderInline(line, `${key}-${index}`);
    // biome-ignore lint/suspicious/noArrayIndexKey: lines of a static text.
    return index === 0 ? parts : [<br key={`${key}-br-${index}`} />, ...parts];
  });
}

const HEADING_CLASS = ["text-[15px]", "text-[14px]", "text-[13px]"];

export function Markdown({ source }: { source: string }) {
  return (
    <div className="flex flex-col gap-2 text-[13px] leading-relaxed break-words">
      {parseBlocks(source).map((block, index) => {
        const key = `b${index}`;
        switch (block.kind) {
          case "heading":
            return (
              <p
                key={key}
                className={`font-semibold ${HEADING_CLASS[Math.min(block.level, 3) - 1]}`}
              >
                {renderInline(block.text, key)}
              </p>
            );
          case "paragraph":
            return <p key={key}>{lines(block.text, key)}</p>;
          case "list": {
            const Tag = block.ordered ? "ol" : "ul";
            return (
              <Tag
                key={key}
                className={`flex flex-col gap-1 pl-5 ${block.ordered ? "list-decimal" : "list-disc"}`}
              >
                {block.items.map((item, i) => {
                  const task = TASK.exec(item);
                  return task ? (
                    // biome-ignore lint/suspicious/noArrayIndexKey: items of a static text.
                    <li key={i} className="flex list-none items-baseline gap-1.5 -ml-5">
                      <input
                        type="checkbox"
                        checked={task[1] !== " "}
                        disabled
                        readOnly
                        className="translate-y-px"
                        aria-hidden
                      />
                      <span>{renderInline(task[2] ?? "", `${key}-${i}`)}</span>
                    </li>
                  ) : (
                    // biome-ignore lint/suspicious/noArrayIndexKey: items of a static text.
                    <li key={i}>{renderInline(item, `${key}-${i}`)}</li>
                  );
                })}
              </Tag>
            );
          }
          case "quote":
            return (
              <blockquote key={key} className="border-l-2 border-border pl-3 text-fg-muted">
                {lines(block.text, key)}
              </blockquote>
            );
          case "code":
            // A database the assistant proposes (#278): summed up, not shown as JSON.
            if (block.lang === DATABASE_FENCE)
              return <DatabaseSummary key={key} text={block.text} />;
            return (
              <pre
                key={key}
                className="overflow-x-auto rounded-md bg-bg-hover p-2 font-mono text-[12px] leading-snug"
              >
                <code>{block.text}</code>
              </pre>
            );
          case "rule":
            return <hr key={key} className="border-border" />;
          case "table":
            return (
              <div key={key} className="overflow-x-auto">
                <table className="text-[12px]">
                  <thead>
                    <tr>
                      {block.head.map((cell, i) => (
                        <th
                          // biome-ignore lint/suspicious/noArrayIndexKey: cells of a static text.
                          key={i}
                          className="border border-border px-2 py-1 text-left font-semibold"
                        >
                          {renderInline(cell, `${key}-h${i}`)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {block.rows.map((row, r) => (
                      // biome-ignore lint/suspicious/noArrayIndexKey: rows of a static text.
                      <tr key={r}>
                        {row.map((cell, i) => (
                          // biome-ignore lint/suspicious/noArrayIndexKey: cells of a static text.
                          <td key={i} className="border border-border px-2 py-1">
                            {renderInline(cell, `${key}-${r}-${i}`)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
        }
        return null;
      })}
    </div>
  );
}
