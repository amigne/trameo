import { describe, expect, it } from "vitest";
import { base64UrlToBytes, deviceName, endpointHash } from "./push.ts";

describe("push helpers", () => {
  it("decodes base64url", () => {
    expect(Array.from(base64UrlToBytes("AQID_-8"))).toEqual([1, 2, 3, 255, 239]);
  });

  it("names the device", () => {
    expect(
      deviceName("Mozilla/5.0 (X11; Linux x86_64; rv:150.0) Gecko/20100101 Firefox/150.0"),
    ).toBe("Firefox · Linux");
    expect(
      deviceName(
        "Mozilla/5.0 (Linux; Android 16) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0 Mobile Safari/537.36",
      ),
    ).toBe("Chrome · Android");
  });

  it("hashes the endpoint like the server", async () => {
    // sha256("https://push.example.org/send/abc123")[:32], as the server computes it.
    expect(await endpointHash("https://push.example.org/send/abc123")).toBe(
      "294214a5ee163559ffea4e9186b44792",
    );
  });
});
