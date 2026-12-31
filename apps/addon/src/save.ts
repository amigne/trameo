/** Saves an article: its images first, then the page, whose text names them. */
import { type Article, label, MAX_IMAGES, shortened } from "./page.ts";
import { type Connection, ServerError, savePage, sendImage } from "./server.ts";

export interface Saved {
  readonly created: boolean;
  readonly found: boolean;
  readonly cut: boolean;
  /** Images left as links. */
  readonly missing: number;
}

const AT_ONCE = 4;

/**
 * `load` gives the content of an image, or null when it cannot be read. An image that is
 * not copied stays a link to it, and never stops the page from being saved: only a token
 * no longer valid does.
 */
export async function saveArticle(
  to: Connection,
  article: Article,
  load: (src: string) => Promise<Blob | null>,
): Promise<Saved> {
  const ids = new Map<number, string>();
  const waiting = article.images.slice(0, MAX_IMAGES).map((image, index) => ({ image, index }));
  const worker = async () => {
    for (let next = waiting.shift(); next; next = waiting.shift()) {
      const { image, index } = next;
      try {
        const content = await load(image.src);
        if (content) ids.set(index, await sendImage(to, content, imageName(image.src)));
      } catch (error) {
        if (error instanceof ServerError && error.problem.kind === "revoked") throw error;
      }
    }
  };
  await Promise.all(Array.from({ length: AT_ONCE }, worker));
  // Longer than the article read: an image left out becomes a link, with its whole address.
  const whole = withImages(article, ids);
  const markdown = shortened(whole);
  const created = await savePage(to, {
    url: article.url,
    title: article.title.slice(0, 2000),
    markdown,
  });
  return {
    created,
    found: article.found,
    cut: article.cut || markdown !== whole,
    missing: article.images.length - ids.size,
  };
}

/** The text with the images sent, and a link for each of the others. */
export function withImages(article: Article, ids: ReadonlyMap<number, string>): string {
  return article.markdown.replace(
    /!\[((?:\\.|[^\]\\])*)\]\(images\/pending-(\d+)\)/g,
    (whole, alt: string, number: string) => {
      const index = Number(number);
      const image = article.images[index];
      const id = ids.get(index);
      if (id) return `![${alt}](images/${id})`;
      if (!image) return whole;
      if (!/^https?:/i.test(image.src)) return alt;
      return `[${alt || label(imageName(image.src))}](<${image.src.replace(/[<>]/g, encodeURIComponent)}>)`;
    },
  );
}

/** The name of an image, from its address. */
export function imageName(src: string): string {
  try {
    const url = new URL(src);
    if (url.protocol === "data:" || url.protocol === "blob:") return "image";
    return decodeURIComponent(url.pathname.split("/").pop() ?? "").slice(0, 200) || "image";
  } catch {
    return "image";
  }
}
