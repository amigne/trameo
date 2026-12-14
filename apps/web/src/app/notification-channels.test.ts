import { describe, expect, it } from "vitest";
import { isPublicNtfy, newSecret, ntfyUrl, parseHeaders } from "./notification-channels.ts";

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

describe("parseHeaders", () => {
  it("reads one header per line", () => {
    expect(parseHeaders("Authorization: Bearer a:b\n\n X-Key : 1 ")).toEqual({
      Authorization: "Bearer a:b",
      "X-Key": "1",
    });
    expect(parseHeaders("")).toEqual({});
  });

  it("refuses a line without a name", () => {
    expect(parseHeaders("no colon")).toBeNull();
    expect(parseHeaders(": value")).toBeNull();
    expect(parseHeaders("bad name: v")).toBeNull();
  });
});

describe("newSecret", () => {
  it("is long and random", () => {
    expect(newSecret()).toMatch(/^[0-9a-f]{48}$/);
    expect(newSecret()).not.toBe(newSecret());
  });
});
