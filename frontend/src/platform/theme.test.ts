import { describe, expect, it } from "vitest";
import { applyTheme } from "./theme";

describe("applyTheme", () => {
  it("adds dark class and color scheme", () => {
    const root = document.createElement("div");

    applyTheme(root, true);

    expect(root.classList.contains("dark")).toBe(true);
    expect(root.style.colorScheme).toBe("dark");
  });

  it("removes dark class and restores light color scheme", () => {
    const root = document.createElement("div");
    root.classList.add("dark");
    root.style.colorScheme = "dark";

    applyTheme(root, false);

    expect(root.classList.contains("dark")).toBe(false);
    expect(root.style.colorScheme).toBe("light");
  });
});
