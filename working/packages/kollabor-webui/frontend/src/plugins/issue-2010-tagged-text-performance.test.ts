import { expect, it, vi } from "vitest";
import { splitPluginTags } from "./tagged-text";

it("pairs one close with the nearest of many repeated unclosed tags within the time limit", () => {
  const matchAll = vi.spyOn(String.prototype, "matchAll");
  try {
    const started = performance.now();
    const parts = splitPluginTags("<x>".repeat(200000) + "</x>", ["x"]);

    expect(performance.now() - started).toBeLessThan(1500);
    expect(parts).toEqual([
      { type: "text", text: "<x>".repeat(199999) },
      { type: "tag", name: "x", content: "" },
    ]);
    expect(matchAll).not.toHaveBeenCalled();
  } finally {
    matchAll.mockRestore();
  }
});
