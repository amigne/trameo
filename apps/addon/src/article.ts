/**
 * The article of a page, read in the page itself: its title, its text in Markdown without
 * menus nor ads (Readability, the reader view of Firefox), and its images.
 */
import { isProbablyReaderable, Readability } from "@mozilla/readability";
import TurndownService from "turndown";
import { type Article, label, oneLine, type PageImage, shortened } from "./page.ts";

/** Escapes the bars of a cell of a table, but those that are already (`a\\|b` in code). */
function escapeBars(cell: string): string {
  return cell.replace(/\\.|\|/g, (sign) => (sign === "|" ? "\\|" : sign));
}

/** Characters under which a text is an article only if the page looks like one. */
const MIN_TEXT = 250;
/** An image this small only counts the visits. */
const TRACKER = 3;

export function readArticle(page: Document): Article {
  const url = page.location?.href ?? page.URL;
  const base = page.baseURI || url;
  const shown = shownImages(page);
  const readable = isProbablyReaderable(page);
  // Readability changes the document it reads: a copy.
  const parsed = new Readability(page.cloneNode(true) as Document).parse();
  const title = (parsed?.title || page.title || "").trim();
  const text = (parsed?.textContent ?? "").trim();
  if (!parsed?.content || !(readable || text.length >= MIN_TEXT)) {
    return { url, title, markdown: "", found: false, cut: false, images: [] };
  }
  const content = new DOMParser().parseFromString(parsed.content, "text/html");
  const { markdown, images } = toMarkdown(content.body, base, shown);
  const kept = shortened(markdown);
  return {
    url,
    title,
    markdown: kept,
    found: markdown !== "",
    cut: kept !== markdown,
    images,
  };
}

/** The images as the page shows them: the file the browser chose, and its size. */
function shownImages(page: Document): Map<string, { src: string; tracker: boolean }> {
  const found = new Map<string, { src: string; tracker: boolean }>();
  for (const image of page.querySelectorAll("img")) {
    if (!image.src) continue;
    found.set(image.src, {
      src: image.currentSrc || image.src,
      tracker:
        image.complete &&
        image.naturalWidth > 0 &&
        image.naturalWidth <= TRACKER &&
        image.naturalHeight <= TRACKER,
    });
  }
  return found;
}

function absolute(address: string | null | undefined, base: string): string | null {
  if (!address) return null;
  try {
    return new URL(address, base).href;
  } catch {
    return null;
  }
}

/** What Markdown cannot write inside a link: a block, or an image, written as a block. */
const APART =
  "img, address, article, aside, blockquote, details, div, dl, dd, dt, figcaption, figure, footer, h1, h2, h3, h4, h5, h6, header, hr, li, main, nav, ol, p, pre, section, table, ul, iframe, embed, video, audio";

/** Moves the link of a card onto each of its texts, its images beside them (#974). */
function linkTexts(link: Element, within: Element): void {
  let run: ChildNode[] = [];
  const close = () => {
    if (run.some((node) => node.textContent?.trim())) {
      const part = link.cloneNode(false) as Element;
      run[0]?.before(part);
      part.append(...run);
    }
    run = [];
  };
  for (const node of [...within.childNodes]) {
    const apart =
      node.nodeType === 1 &&
      ((node as Element).matches(APART) || (node as Element).querySelector(APART) !== null);
    if (!apart) {
      run.push(node);
      continue;
    }
    close();
    linkTexts(link, node as Element);
  }
  close();
  if (within === link) link.replaceWith(...link.childNodes);
}

export function toMarkdown(
  body: HTMLElement,
  base: string,
  shown: ReadonlyMap<string, { src: string; tracker: boolean }> = new Map(),
): { markdown: string; images: PageImage[] } {
  const images: PageImage[] = [];
  for (const image of [...body.querySelectorAll("img")]) {
    const written =
      image.getAttribute("src") || image.getAttribute("srcset")?.trim().split(/[\s,]/)[0];
    const src = absolute(written, base);
    const known = src ? shown.get(src) : undefined;
    if (!src || known?.tracker) {
      image.remove();
      continue;
    }
    const kept = { src: known?.src ?? src, alt: oneLine(image.getAttribute("alt") ?? "") };
    let index = images.findIndex((other) => other.src === kept.src);
    if (index < 0) index = images.push(kept) - 1;
    image.setAttribute("data-trameo", String(index));
    // A link around an image alone is the image in large: the image itself is kept.
    const link = image.closest("a");
    if (link && !link.textContent?.trim()) link.replaceWith(...link.childNodes);
  }
  // Lines of code that end with `<br>`: the text alone, read below, would join them (#973).
  for (const end of [...body.querySelectorAll("pre br")]) end.replaceWith("\n");
  for (const link of body.querySelectorAll("a[href]")) {
    const href = absolute(link.getAttribute("href"), base);
    if (href && /^(https?|mailto|tel):/i.test(href)) {
      link.setAttribute("href", href);
      if (link.querySelector(APART)) linkTexts(link, link);
    } else link.removeAttribute("href");
  }
  // A video or another page shown in this one: a link to it.
  for (const frame of [...body.querySelectorAll("iframe, embed, video, audio")]) {
    const src = absolute(
      frame.getAttribute("src") ?? frame.querySelector("source")?.getAttribute("src"),
      base,
    );
    if (!src || !/^https?:/i.test(src)) {
      frame.remove();
      continue;
    }
    const link = body.ownerDocument.createElement("a");
    link.setAttribute("href", src);
    link.textContent = src;
    const line = body.ownerDocument.createElement("p");
    line.append(link);
    frame.replaceWith(line);
  }
  return { markdown: converter().turndown(body).trim(), images };
}

function converter(): TurndownService {
  const service = new TurndownService({
    headingStyle: "atx",
    codeBlockStyle: "fenced",
    bulletListMarker: "-",
    emDelimiter: "*",
    hr: "---",
  });
  const escapeMarkdown = service.escape.bind(service);
  // Signs that Trameo reads beside those Turndown knows: formulas, highlighted text, and the
  // HTML and its entities that the text only shows (#961). Turndown has escaped the
  // backslashes of the text. An `&` alone stays: it is common in the addresses.
  service.escape = (text) =>
    escapeMarkdown(text).replace(/\$|==|<|&(?=#?\w+;)/g, (signs) =>
      signs.replace(/./g, (sign) => `\\${sign}`),
    );
  service.remove(["script", "style", "noscript", "button"]);
  service.addRule("image", {
    filter: "img",
    replacement: (_, node) => {
      const image = node as HTMLElement;
      const index = image.getAttribute("data-trameo");
      if (index === null) return "";
      return `\n\n![${label(image.getAttribute("alt") ?? "")}](images/pending-${index})\n\n`;
    },
  });
  service.addRule("strikethrough", {
    filter: (node) => ["DEL", "S", "STRIKE"].includes(node.nodeName),
    replacement: (content) => (content.trim() ? `~~${content}~~` : content),
  });
  service.addRule("preformatted", {
    filter: (node) => node.nodeName === "PRE" && node.firstElementChild?.nodeName !== "CODE",
    replacement: (_, node) => {
      const code = (node.textContent ?? "").replace(/\n$/, "");
      const longest = Math.max(2, ...[...code.matchAll(/`+/g)].map((run) => run[0].length));
      const fence = "`".repeat(longest + 1);
      return `\n\n${fence}\n${code}\n${fence}\n\n`;
    },
  });
  service.addRule("table", {
    filter: "table",
    replacement: (content, node) => {
      const rows = [...(node as HTMLTableElement).querySelectorAll("tr")]
        .filter((row) => row.closest("table") === node)
        .map((row) => [...row.children]);
      const width = Math.max(0, ...rows.map((row) => row.length));
      // A table of one column only lays the page out.
      if (width < 2) return `\n\n${content.trim()}\n\n`;
      const line = (cells: string[]) =>
        `| ${Array.from({ length: width }, (_, i) => cells[i] ?? "").join(" | ")} |`;
      const written = rows.map((row) =>
        line(
          row.map((cell) =>
            escapeBars(oneLine(service.turndown(cell as HTMLElement).replace(/\n+/g, " "))),
          ),
        ),
      );
      return `\n\n${[written[0], line(Array(width).fill("---")), ...written.slice(1)].join("\n")}\n\n`;
    },
  });
  return service;
}
