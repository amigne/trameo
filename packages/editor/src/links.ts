/**
 * Link marks, the same whether the page is being edited or read-only:
 * - a click opens the link in a new tab (the cursor does not move), except a link to a
 *   heading of the same page (`#anchor`, the table of contents): a plain left click
 *   scrolls to that heading instead. It opens on the
 *   button release rather than on `click`: a script that touches the link on mousedown
 *   (a browser extension) makes ProseMirror redraw it, the pressed element is detached
 *   and Chromium then fires no `click` at all;
 * - hovering a link for a second shows its address;
 * - a right click (editable page) opens the link toolbox: address, edit, remove
 *   (`LinkBubble`). On a read-only page the browser menu stays (copy the address…).
 */
import { type Editor, Extension } from "@tiptap/core";
import { Plugin, PluginKey, TextSelection } from "@tiptap/pm/state";
import type { EditorView } from "@tiptap/pm/view";
import { instancePageTarget, pageHostOf } from "./pages.ts";

const HOVER_DELAY = 1000;
/** Plugin key of the link toolbox (`LinkBubble`). */
export const LINK_BUBBLE = "trameoLinkBubble";

/** The schemes a link may open: web, mail and phone (#569). */
const LINK_SCHEMES: readonly string[] = ["http:", "https:", "mailto:", "tel:"];

/** Whether `href` starts with a scheme a link may open (`javascript:`, `data:`… may not). */
export function hasLinkScheme(href: string): boolean {
  const scheme = /^[a-z][a-z0-9+.-]*:/i.exec(href.trim())?.[0];
  return scheme !== undefined && LINK_SCHEMES.includes(scheme.toLowerCase());
}

/**
 * The address a link may open, resolved against `base`, or null when its scheme is not a
 * web, mail or phone one (`javascript:`, `data:`…) or it cannot be read.
 */
export function safeLinkHref(href: string, base = window.location.href): string | null {
  let url: URL;
  try {
    url = new URL(href, base);
  } catch {
    return null;
  }
  return LINK_SCHEMES.includes(url.protocol) ? url.href : null;
}

/** Opens a link in a new tab (only web, mail and phone addresses). */
export function openHref(href: string): void {
  const safe = safeLinkHref(href);
  if (!safe) return;
  // A real link click rather than `window.open` with features: browsers (Vivaldi…) may
  // treat the latter as a popup and block it.
  const anchor = document.createElement("a");
  anchor.href = safe;
  anchor.target = "_blank";
  anchor.rel = "noopener noreferrer";
  anchor.click();
}

/**
 * Anchor targeted by a link to a heading of the same page (`#anchor`), or null for any
 * other address.
 */
export function sameDocumentAnchor(href: string): string | null {
  if (!href.startsWith("#") || href.length < 2) return null;
  try {
    return decodeURIComponent(href.slice(1));
  } catch {
    return href.slice(1);
  }
}

/** The link mark under the pointer, or null (page links are nodes with their own clicks). */
function linkAt(root: HTMLElement, target: EventTarget | null): HTMLAnchorElement | null {
  if (!(target instanceof Element)) return null;
  const link = target.closest("a[href]");
  if (!(link instanceof HTMLAnchorElement) || !root.contains(link)) return null;
  return link.closest(".trameo-page-link") ? null : link;
}

/**
 * Address of the link mark under the pointer. When the pressed anchor was detached
 * (redrawn after a foreign change), the mark is read at the pointer coordinates.
 */
function hrefAt(view: EditorView, event: MouseEvent): string | null {
  const link = linkAt(view.dom, event.target);
  if (link) return link.getAttribute("href");
  const target = event.target;
  if (!(target instanceof Element) || target.isConnected || !target.closest("a[href]")) {
    return null;
  }
  const at = view.posAtCoords({ left: event.clientX, top: event.clientY });
  if (!at) return null;
  const $pos = view.state.doc.resolve(at.pos);
  const marks = [...$pos.marks(), ...($pos.nodeAfter?.marks ?? [])];
  const mark = marks.find((m) => m.type.name === "link");
  return mark ? String(mark.attrs.href ?? "") : null;
}

/** Pointer movement beyond which a press on a link is no longer a click. */
const CLICK_SLOP = 6;

declare module "@tiptap/core" {
  interface Storage {
    trameoLinks: { menu: boolean };
  }
}

/** True while the link toolbox opened by a right click should show. */
export function linkMenuOpen(editor: Editor): boolean {
  return editor.storage.trameoLinks?.menu ?? false;
}

export function closeLinkMenu(editor: Editor): void {
  if (editor.storage.trameoLinks) editor.storage.trameoLinks.menu = false;
}

/** Address shown after hovering a link for a second. */
class HoverAddress {
  #tip: HTMLDivElement | null = null;
  #timer: number | undefined;
  #link: HTMLAnchorElement | null = null;

  constructor(
    private readonly view: EditorView,
    private readonly storage: { menu: boolean },
  ) {
    view.dom.addEventListener("mouseover", this.#over);
    view.dom.addEventListener("mouseout", this.#out);
    view.dom.addEventListener("mousedown", this.hide);
  }

  #over = (event: MouseEvent) => {
    const link = linkAt(this.view.dom, event.target);
    if (link === this.#link) return;
    this.hide();
    if (!link) return;
    this.#link = link;
    this.#timer = window.setTimeout(() => this.#show(link), HOVER_DELAY);
  };

  #out = (event: MouseEvent) => {
    if (this.#link && !this.#link.contains(event.relatedTarget as Node | null)) this.hide();
  };

  #show(link: HTMLAnchorElement) {
    const tip = document.createElement("div");
    tip.className = "trameo-link-address";
    tip.setAttribute("role", "tooltip");
    tip.textContent = link.href;
    document.body.append(tip);
    const box = link.getBoundingClientRect();
    const width = tip.getBoundingClientRect().width;
    const left = Math.max(8, Math.min(box.left, window.innerWidth - width - 8));
    tip.style.left = `${left + window.scrollX}px`;
    tip.style.top = `${box.bottom + window.scrollY + 6}px`;
    this.#tip = tip;
  }

  /** The toolbox closes once the cursor leaves the link (or a range is selected). */
  update(view: EditorView) {
    if (!this.storage.menu) return;
    const { empty, $from } = view.state.selection;
    const inLink = $from.marks().some((mark) => mark.type.name === "link");
    if (!empty || !inLink) this.storage.menu = false;
  }

  hide = () => {
    window.clearTimeout(this.#timer);
    this.#tip?.remove();
    this.#tip = null;
    this.#link = null;
  };

  destroy() {
    this.hide();
    this.view.dom.removeEventListener("mouseover", this.#over);
    this.view.dom.removeEventListener("mouseout", this.#out);
    this.view.dom.removeEventListener("mousedown", this.hide);
  }
}

export const LinkClick = Extension.create<object, { menu: boolean }>({
  name: "trameoLinks",
  addStorage() {
    return { menu: false };
  },
  addProseMirrorPlugins() {
    const storage = this.storage;
    const editor = this.editor;
    // The press on a link, opened when the same button is released nearby.
    let pressed: {
      href: string;
      button: number;
      x: number;
      y: number;
      modified: boolean;
    } | null = null;
    const press = (view: EditorView, event: MouseEvent) => {
      pressed = null;
      if (event.button !== 0 && event.button !== 1) return false;
      const href = hrefAt(view, event);
      if (href === null) return false;
      event.preventDefault();
      pressed = {
        href,
        button: event.button,
        x: event.clientX,
        y: event.clientY,
        modified: event.ctrlKey || event.metaKey || event.shiftKey,
      };
      return true;
    };
    return [
      new Plugin({
        key: new PluginKey("trameoLinks"),
        view: (view) => {
          const hover = new HoverAddress(view, storage);
          // ProseMirror drops events whose target left the document before reaching
          // `handleDOMEvents`: a press on a link redrawn during mousedown comes here.
          const detached = (event: MouseEvent) => {
            if (event.target instanceof Node && !event.target.isConnected) press(view, event);
          };
          view.dom.addEventListener("mousedown", detached);
          return {
            update: (v: EditorView) => hover.update(v),
            destroy: () => {
              view.dom.removeEventListener("mousedown", detached);
              hover.destroy();
            },
          };
        },
        props: {
          handleDOMEvents: {
            // The cursor stays where it was: a click on a link only opens it.
            mousedown: (view, event) => press(view, event),
            mouseup: (_view, event) => {
              const press = pressed;
              pressed = null;
              if (!press || event.button !== press.button) return false;
              const moved = Math.hypot(event.clientX - press.x, event.clientY - press.y);
              if (moved > CLICK_SLOP) return false;
              event.preventDefault();
              const anchor = sameDocumentAnchor(press.href);
              // A heading of the page: scrolled to in place (a middle or modified click
              // still opens a new tab).
              if (anchor !== null && press.button === 0 && !press.modified) {
                editor.commands.revealAnchor(anchor);
                return true;
              }
              // A web link to a page of this instance opens inside Trameo, not the browser
              // (#782); a middle or modified click opens it in a new application tab (#186).
              const page = instancePageTarget(press.href);
              const host = page && pageHostOf(editor);
              if (page && host) {
                host.open(page.id, page.anchor, { newTab: press.button === 1 || press.modified });
                return true;
              }
              openHref(press.href);
              return true;
            },
            // Already opened on release: the browser does not follow the link itself.
            click: (view, event) => {
              if (!linkAt(view.dom, event.target)) return false;
              event.preventDefault();
              return true;
            },
            auxclick: (view, event) => {
              if (!linkAt(view.dom, event.target)) return false;
              event.preventDefault();
              return true;
            },
            contextmenu: (view, event) => {
              if (hrefAt(view, event) === null || !view.editable) return false;
              event.preventDefault();
              const at = view.posAtCoords({ left: event.clientX, top: event.clientY });
              if (!at) return true;
              storage.menu = true;
              view.focus();
              view.dispatch(
                view.state.tr
                  .setSelection(TextSelection.create(view.state.doc, at.pos))
                  // The browser may have put the cursor there already (Firefox): the
                  // selection does not change, so the bubble is told to show.
                  .setMeta(LINK_BUBBLE, "show"),
              );
              return true;
            },
          },
        },
      }),
    ];
  },
});
