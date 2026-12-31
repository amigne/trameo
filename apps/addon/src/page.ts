/** A page read, on its way from the tab to the server. */
export interface PageImage {
  readonly src: string;
  readonly alt: string;
}

export interface Article {
  readonly url: string;
  readonly title: string;
  /** Empty when no article was found. Its images are written `images/pending-<number>`. */
  readonly markdown: string;
  readonly found: boolean;
  /** Its end is missing: longer than what a server takes. */
  readonly cut: boolean;
  readonly images: readonly PageImage[];
}

/** Images a server takes with one page. */
export const MAX_IMAGES = 100;

/** Characters of Markdown a server takes with one page. */
export const MAX_MARKDOWN = 1_000_000;

/**
 * A text no longer than what a server takes: cut after its last paragraph that fits, or after
 * a word when a paragraph would take away more than half of the text (#972).
 */
export function shortened(markdown: string): string {
  if (markdown.length <= MAX_MARKDOWN) return markdown;
  for (const end of ["\n\n", "\n", " "]) {
    const at = markdown.lastIndexOf(end, MAX_MARKDOWN);
    if (at >= MAX_MARKDOWN / 2) return markdown.slice(0, at);
  }
  // Neither half a character nor a backslash that escapes nothing.
  return markdown.slice(0, MAX_MARKDOWN).replace(/[\uD800-\uDBFF]$|\\$/, "");
}

export const oneLine = (text: string) => text.replace(/\s+/g, " ").trim();
/** Text between the brackets of a link or an image. */
export const label = (text: string) => oneLine(text).replace(/[\\[\]<]|&(?=#?\w+;)/g, "\\$&");
