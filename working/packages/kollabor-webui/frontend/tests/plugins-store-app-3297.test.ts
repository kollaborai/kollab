import { expect, it, vi } from "vitest";
import { EngineApi } from "../src/api";
import { startPluginRuntime } from "../src/plugins/loader";

it("lists plugins in the store app once, with no event stream and no plugin code (#3297)", async () => {
  const api = new EngineApi("https://store.example.test");
  const read = vi.spyOn(api, "json").mockResolvedValue({ plugins: [] });
  const stream = vi.spyOn(api, "streamSse").mockResolvedValue(undefined);
  const stop = startPluginRuntime(api, { pathname: "/index.html", search: "" }, true);
  try {
    await vi.waitFor(() => expect(read).toHaveBeenCalledWith("/plugins", { cache: "no-store" }));
    expect(read).toHaveBeenCalledOnce();
    expect(stream).not.toHaveBeenCalled();
  } finally {
    stop();
  }
});
