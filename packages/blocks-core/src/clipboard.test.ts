// @vitest-environment happy-dom
/** Copying rich content without `navigator.clipboard` (#68): instances served over HTTP. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { copyHtml } from "./clipboard.ts";

/** The old copy command, as a browser runs it: a "copy" event on the page. */
function fakeCopyCommand(data: DataTransfer | null) {
  return vi.fn(() => {
    const event = new Event("copy", { bubbles: true, cancelable: true }) as ClipboardEvent;
    Object.defineProperty(event, "clipboardData", { value: data });
    document.body.dispatchEvent(event);
    return true;
  });
}

describe("copyHtml without navigator.clipboard", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("fills the copy event with the HTML and the text", async () => {
    vi.stubGlobal("isSecureContext", false);
    const data = new DataTransfer();
    const exec = fakeCopyCommand(data);
    document.execCommand = exec;
    const other = vi.fn();
    document.body.addEventListener("copy", other);

    expect(await copyHtml("<p>Hi</p>", "Hi")).toBe(true);
    expect(data.getData("text/html")).toBe("<p>Hi</p>");
    expect(data.getData("text/plain")).toBe("Hi");
    // The editor around the button does not replace it with its own selection.
    expect(other).not.toHaveBeenCalled();
    document.body.removeEventListener("copy", other);
  });

  it("fails when the browser gives no clipboard data", async () => {
    vi.stubGlobal("isSecureContext", false);
    document.execCommand = fakeCopyCommand(null);
    expect(await copyHtml("<p>Hi</p>", "Hi")).toBe(false);
  });

  it("leaves no listener behind", async () => {
    vi.stubGlobal("isSecureContext", false);
    document.execCommand = fakeCopyCommand(new DataTransfer());
    await copyHtml("<p>Hi</p>", "Hi");
    const later = new DataTransfer();
    const event = new Event("copy", { bubbles: true }) as ClipboardEvent;
    Object.defineProperty(event, "clipboardData", { value: later });
    document.body.dispatchEvent(event);
    expect(later.getData("text/html")).toBe("");
  });
});
