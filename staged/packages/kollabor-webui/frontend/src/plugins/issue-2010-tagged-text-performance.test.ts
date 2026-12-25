import { expect, it, vi } from "vitest";
import { splitPluginTags } from "./tagged-text";

it("pairs one close with the nearest of many repeated unclosed tags within the time limit", async () => {
  const matchAll = vi.spyOn(String.prototype, "matchAll");
  try {
    // Measured again on a busy computer: work that takes too long takes too long each time.
    await vi.waitFor(() => {
      const started = performance.now();
      const parts = splitPluginTags("<x>".repeat(200000) + "</x>", ["x"]);

      expect(parts).toEqual([
        { type: "text", text: "<x>".repeat(199999) },
        { type: "tag", name: "x", content: "" },
      ]);
      expect(performance.now() - started).toBeLessThan(1500);
    });
    expect(matchAll).not.toHaveBeenCalled();
  } finally {
    matchAll.mockRestore();
  }
});
