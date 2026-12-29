// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { GalleryView } from "@/components/media/gallery-view";

describe("sent image gallery retry (#2258)", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.append(container);
    root = createRoot(container);
  });

  afterEach(async () => {
    await act(async () => root.unmount());
    container.remove();
  });

  it("shows the request error and retries the selected session", async () => {
    const listMedia = vi.fn()
      .mockRejectedValueOnce(new Error("Media service unavailable"))
      .mockResolvedValueOnce({
        session_id: "mobile-session",
        media: [{ ref: "image-1", mime: "image/png" }],
      });
    const api = {
      listMedia,
      listArtifacts: vi.fn(async () => ({ session_id: "mobile-session", artifacts: [] })),
    } as unknown as EngineApi;

    await act(async () => {
      root.render(<GalleryView api={api} sessionId="mobile-session" />);
    });

    expect(container.textContent).toContain("Media service unavailable");
    const retry = Array.from(container.querySelectorAll("button")).find(
      (button) => button.textContent?.includes("Retry"),
    );
    expect(retry).toBeDefined();

    await act(async () => {
      retry?.click();
    });

    expect(listMedia).toHaveBeenCalledTimes(2);
    expect(listMedia).toHaveBeenLastCalledWith("mobile-session");
    expect(container.querySelector('button[aria-label="Open image"]')).not.toBeNull();
  });
});
