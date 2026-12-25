// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { EngineApi } from "@/api";
import { MediaImageProvider, MediaSessionProvider, MediaThumb } from "@/components/media/media-view";

const NativeURL = URL;

describe("workspace-scoped media refs (#1926)", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement("div");
    document.body.append(container);
    root = createRoot(container);
    const URLWithObjectUrls = class extends NativeURL {};
    Object.defineProperty(URLWithObjectUrls, "createObjectURL", {
      value: vi.fn(() => "blob:workspace-image"),
    });
    Object.defineProperty(URLWithObjectUrls, "revokeObjectURL", { value: vi.fn() });
    vi.stubGlobal("URL", URLWithObjectUrls);
  });

  afterEach(async () => {
    await act(async () => root.unmount());
    container.remove();
    vi.unstubAllGlobals();
  });

  it("includes the active session when fetching a stored image", async () => {
    const request = vi.fn(async () => ({
      ok: true,
      blob: async () => new Blob(["image"]),
    }));
    const api = {
      request,
      listMedia: vi.fn(async (sessionId: string) => ({ session_id: sessionId, media: [] })),
    } as unknown as EngineApi;

    await act(async () => {
      root.render(
        <MediaSessionProvider api={api} sessionId="workspace two">
          <MediaImageProvider api={api}>
            <MediaThumb ref_="20261203-120000-abcd" />
          </MediaImageProvider>
        </MediaSessionProvider>,
      );
    });

    expect(request).toHaveBeenCalledWith(
      "/media/20261203-120000-abcd?session_id=workspace%20two",
    );
  });
});
