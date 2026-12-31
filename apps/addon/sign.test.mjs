// @vitest-environment node
import { createHmac } from "node:crypto";
import { afterEach, describe, expect, it, vi } from "vitest";
import { manifest, numericVersion } from "./manifest.mjs";
import { sign } from "./sign.mjs";

describe("manifest", () => {
  it("writes the version as browsers take it", () => {
    expect(numericVersion("1.2.3")).toBe("1.2.3");
    expect(numericVersion("1.2.3-dev")).toBe("1.2.3");
    expect(numericVersion("1.2.3-rc.2")).toBe("1.2.3.2");
  });

  it("asks for nothing beyond the page shown", () => {
    for (const browser of ["firefox", "chromium"]) {
      const made = manifest(browser, "1.2.3");
      expect(made.permissions).toEqual(["activeTab", "scripting", "storage"]);
      expect(made).not.toHaveProperty("host_permissions");
      expect(made).not.toHaveProperty("content_scripts");
    }
  });
});

describe("sign", () => {
  afterEach(() => vi.unstubAllGlobals());

  const file = (name) => ({ name, content: Buffer.from(name) });
  const run = (options = {}) =>
    sign({
      addon: file("addon.zip"),
      sources: file("sources.zip"),
      guid: "a@b",
      version: "1.2.3",
      issuer: "user:1",
      secret: "hidden",
      every: 1,
      timeout: 1000,
      ...options,
    });

  /** A stand-in for Mozilla. `status` holds what each question about the file answers. */
  function mozilla({
    known = false,
    source = null,
    refuses = false,
    valid = true,
    status = ["unreviewed", "public"],
  } = {}) {
    const calls = [];
    let version = known;
    vi.stubGlobal("fetch", async (url, { method, headers, body }) => {
      const path = url.replace("https://addons.mozilla.org/api/v5/addons", "");
      calls.push(`${method} ${path}`);
      const [head, claims, signature] = headers.Authorization.replace("JWT ", "").split(".");
      const expected = createHmac("sha256", "hidden").update(`${head}.${claims}`);
      expect(signature).toBe(expected.digest("base64url"));
      if (path === "/upload/") {
        expect(body.get("channel")).toBe("unlisted");
        return Response.json({ uuid: "u" });
      }
      if (path === "/upload/u/") {
        return Response.json({ processed: true, valid, validation: { errors: 1 } });
      }
      if (method === "PUT") {
        expect(JSON.parse(body)).toEqual({ version: { upload: "u" } });
        version = true;
        return Response.json({ version: { id: 7 } });
      }
      if (method === "PATCH") {
        expect(body.get("source").name).toBe("sources.zip");
        return refuses ? new Response("Too late", { status: 400 }) : Response.json({});
      }
      if (path === "/addon/a%40b/versions/1.2.3/") {
        if (!version) return new Response("", { status: 404 });
        const now = status.length > 1 ? status.shift() : status[0];
        return Response.json({
          id: 7,
          source,
          file: { status: now, url: "https://addons.mozilla.org/x.xpi" },
        });
      }
      return new Response("signed");
    });
    return calls;
  }

  it("sends the add-on and its sources, then takes the signed file", async () => {
    const calls = mozilla();
    expect((await run()).toString()).toBe("signed");
    expect(calls).toContain("PATCH /addon/a%40b/versions/7/");
  });

  it("does not send a version twice", async () => {
    const calls = mozilla({ known: true, source: "https://addons.mozilla.org/sources.zip" });
    expect((await run()).toString()).toBe("signed");
    expect(calls.every((call) => call.startsWith("GET"))).toBe(true);
  });

  it("sends the sources an earlier run did not, without holding back the signed file", async () => {
    let calls = mozilla({ known: true });
    expect((await run()).toString()).toBe("signed");
    expect(calls).toContain("PATCH /addon/a%40b/versions/7/");
    expect(calls).not.toContain("POST /upload/");

    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    calls = mozilla({ known: true, refuses: true });
    expect((await run()).toString()).toBe("signed");
    expect(warn.mock.calls[0][0]).toContain("Too late");
    warn.mockRestore();
  });

  it("stops when Mozilla refuses the add-on, rejects it or does not answer", async () => {
    mozilla({ valid: false });
    await expect(run()).rejects.toThrow("Refused by Mozilla");
    mozilla({ status: ["disabled"] });
    await expect(run()).rejects.toThrow("Rejected by Mozilla");
    mozilla({ status: ["unreviewed"] });
    await expect(run({ timeout: 20 })).rejects.toThrow("in time");
  });
});
