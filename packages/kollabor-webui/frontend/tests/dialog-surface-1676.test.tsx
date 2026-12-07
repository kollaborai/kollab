// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it } from "vitest";

import { Dialog } from "@/components/ui/dialog";
import { PanelDialogSurface } from "@/components/panels/PanelDialogSurface";

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

it("keeps the open settings dialog fixed on screen", async () => {
  await act(async () => {
    root.render(
      <Dialog open>
        <PanelDialogSurface>Settings</PanelDialogSurface>
      </Dialog>,
    );
  });

  const content = document.body.querySelector('[data-slot="dialog-content"]');
  expect(content).not.toBeNull();
  const classes = [...content!.classList];
  expect(classes).toContain("fixed");
  expect(classes).not.toContain("relative");
  expect(classes).not.toContain("static");
  expect(classes).not.toContain("absolute");
  expect(classes).not.toContain("sticky");
});
