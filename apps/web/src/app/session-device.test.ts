import { describe, expect, it } from "vitest";
import { describeDevice } from "./session-device.ts";

describe("describeDevice", () => {
  it("recognizes desktop browsers", () => {
    expect(
      describeDevice("Mozilla/5.0 (X11; Linux x86_64; rv:150.0) Gecko/20100101 Firefox/150.0"),
    ).toEqual({ browser: "Firefox", system: "Linux", mobile: false });
    expect(
      describeDevice(
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36 Edg/150.0.0.0",
      ),
    ).toEqual({ browser: "Edge", system: "Windows", mobile: false });
    expect(
      describeDevice(
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/19.0 Safari/605.1.15",
      ),
    ).toEqual({ browser: "Safari", system: "macOS", mobile: false });
  });

  it("recognizes phones", () => {
    expect(
      describeDevice(
        "Mozilla/5.0 (Linux; Android 16; Pixel 10) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Mobile Safari/537.36",
      ),
    ).toEqual({ browser: "Chrome", system: "Android", mobile: true });
    expect(
      describeDevice(
        "Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/19.0 Mobile/15E148 Safari/604.1",
      ),
    ).toEqual({ browser: "Safari", system: "iOS", mobile: true });
  });

  it("knows nothing of an unknown or missing agent", () => {
    expect(describeDevice(null)).toEqual({ browser: null, system: null, mobile: false });
    expect(describeDevice("curl/8.0")).toEqual({ browser: null, system: null, mobile: false });
  });
});
