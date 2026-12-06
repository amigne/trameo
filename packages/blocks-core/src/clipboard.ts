/**
 * Copy to the clipboard. `navigator.clipboard` only exists over HTTPS (or on localhost):
 * an instance served over HTTP on the local network goes through the old method.
 */
export async function copyText(text: string): Promise<boolean> {
  try {
    if (window.isSecureContext && navigator.clipboard) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // refused: try the old method
  }
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.opacity = "0";
  const active = document.activeElement;
  // Inside a modal window or an open menu, its focus trap would keep the field from being
  // selected.
  (active?.closest("[role='dialog'], dialog, [role='menu']") ?? document.body).append(area);
  area.select();
  let done = false;
  try {
    // Without the selection, the command "succeeds" but copies nothing.
    done = document.activeElement === area && document.execCommand("copy");
  } catch {
    done = false;
  }
  area.remove();
  if (active instanceof HTMLElement) active.focus({ preventScroll: true });
  return done;
}

/**
 * Copy rich content (HTML with a plain-text alternative), so that pasting it in the editor
 * gives back the same blocks. Over HTTP, without `navigator.clipboard`, the old method
 * fills a "copy" event instead. Must run within the click, before any wait.
 */
export async function copyHtml(html: string, text: string): Promise<boolean> {
  if (window.isSecureContext && navigator.clipboard && typeof ClipboardItem !== "undefined") {
    try {
      await navigator.clipboard.write([
        new ClipboardItem({
          "text/html": new Blob([html], { type: "text/html" }),
          "text/plain": new Blob([text], { type: "text/plain" }),
        }),
      ]);
      return true;
    } catch {
      // refused: try the old method
    }
  }
  let filled = false;
  const fill = (event: ClipboardEvent) => {
    if (!event.clipboardData) return;
    event.clipboardData.setData("text/html", html);
    event.clipboardData.setData("text/plain", text);
    event.preventDefault();
    // The editor around the button would otherwise copy its own selection.
    event.stopImmediatePropagation();
    filled = true;
  };
  window.addEventListener("copy", fill, true);
  let done = false;
  try {
    done = document.execCommand("copy");
  } catch {
    done = false;
  } finally {
    window.removeEventListener("copy", fill, true);
  }
  return done && filled;
}
