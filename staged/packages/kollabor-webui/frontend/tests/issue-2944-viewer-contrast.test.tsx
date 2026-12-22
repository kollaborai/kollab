// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it } from "vitest";

import { MediaViewerProvider, useMediaViewer } from "@/components/media/media-view";

function OpenViewer() {
  const open = useMediaViewer();
  return <button onClick={() => open?.([{ ref: "a", mime: "image/png" }, { ref: "b", mime: "image/png" }, { ref: "c", mime: "image/png" }], 1)}>Open</button>;
}

it("keeps viewer controls light against the dark backdrop in light theme", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  try {
    await act(async () => root.render(<MediaViewerProvider><OpenViewer /></MediaViewerProvider>));
    await act(async () => container.querySelector("button")!.click());
    const dialog = container.querySelector('[role="dialog"]')!;
    for (const label of ["Older image", "Newer image", "Close"]) {
      expect(dialog.querySelector(`[aria-label="${label}"]`)?.className).toContain("text-white");
    }
    expect(dialog.textContent).toContain("2 / 3");
  } finally {
    await act(async () => root.unmount());
    container.remove();
  }
});
