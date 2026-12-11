import { describe, expect, it } from "vitest";
import { isPublicNtfy, ntfyUrl } from "./notification-channels.ts";

describe("ntfyUrl", () => {
  it("builds the Apprise address of a topic", () => {
    expect(ntfyUrl({ server: "", topic: "trameo-ana", token: "" })).toBe(
      "ntfys://ntfy.sh/trameo-ana",
    );
    expect(
      ntfyUrl({ server: "http://ntfy.home.lan:8080/", topic: "/alerts/", token: "tk_abc" }),
    ).toBe("ntfy://tk_abc@ntfy.home.lan:8080/alerts");
    expect(ntfyUrl({ server: "https://example.org/ntfy", topic: "t", token: "" })).toBe(
      "ntfys://example.org/ntfy/t",
    );
  });

  it("refuses a missing topic or a bad server", () => {
    expect(ntfyUrl({ server: "", topic: " ", token: "" })).toBeNull();
    expect(ntfyUrl({ server: "", topic: "a b", token: "" })).toBeNull();
    expect(ntfyUrl({ server: "ftp://x.org", topic: "t", token: "" })).toBeNull();
    expect(ntfyUrl({ server: "not a url", topic: "t", token: "" })).toBeNull();
  });

  it("knows the public server", () => {
    expect(isPublicNtfy("")).toBe(true);
    expect(isPublicNtfy("https://ntfy.home.lan")).toBe(false);
  });
});
