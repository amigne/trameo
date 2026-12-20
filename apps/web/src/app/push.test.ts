import { describe, expect, it } from "vitest";
import { base64UrlToBytes, deviceName, endpointHash, forgetPush } from "./push.ts";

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

describe("leaving a browser (#466)", () => {
  const ENDPOINT = "https://push.example.org/send/abc123";

  function fakeSubscription() {
    const calls: string[] = [];
    const subscription = {
      endpoint: ENDPOINT,
      unsubscribe: async () => {
        calls.push("unsubscribe");
        return true;
      },
    } as unknown as PushSubscription;
    return { calls, subscription };
  }

  it("removes this browser's channel, then the subscription", async () => {
    const { calls, subscription } = fakeSubscription();
    await forgetPush(
      async (hash) => {
        calls.push(`remove ${hash}`);
      },
      async () => subscription,
    );
    expect(calls).toEqual(["remove 294214a5ee163559ffea4e9186b44792", "unsubscribe"]);
  });

  it("unsubscribes even when the server cannot be reached", async () => {
    const { calls, subscription } = fakeSubscription();
    await forgetPush(
      async () => {
        throw new Error("offline");
      },
      async () => subscription,
    );
    expect(calls).toEqual(["unsubscribe"]);
  });

  it("does nothing without a subscription", async () => {
    let asked = false;
    await forgetPush(
      async () => {
        asked = true;
      },
      async () => null,
    );
    expect(asked).toBe(false);
  });
});
