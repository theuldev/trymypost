import { describe, expect, it } from "vitest";
import { resolveApiBaseUrl } from "./runtime";

describe("resolveApiBaseUrl", () => {
  it("defaults to the same-origin API path", () => {
    expect(
      resolveApiBaseUrl({ isDevelopment: false, configuredApiUrl: "" }),
    ).toBe("/api/v1");
    expect(
      resolveApiBaseUrl({ isDevelopment: true, configuredApiUrl: undefined }),
    ).toBe("/api/v1");
  });

  it("uses the configured API URL without trailing slashes", () => {
    expect(
      resolveApiBaseUrl({
        isDevelopment: false,
        configuredApiUrl: "https://api.example.com/api/v1/",
      }),
    ).toBe("https://api.example.com/api/v1");
  });
});
