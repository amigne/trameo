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
