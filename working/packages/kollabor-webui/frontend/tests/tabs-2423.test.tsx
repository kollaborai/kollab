// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it } from "vitest";
import { Tabs, TabsList, TabsTrigger } from "../src/components/ui/tabs";

it("renders an underline on the selected tab without a capsule track or pill", () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  act(() => root.render(<Tabs defaultValue="shape"><TabsList><TabsTrigger value="shape">Shape</TabsTrigger><TabsTrigger value="eyes">Eyes</TabsTrigger></TabsList></Tabs>));
  const list = host.querySelector('[role="tablist"]')!;
  const selected = host.querySelector('[role="tab"][aria-selected="true"]')!;
  expect(list.className).not.toMatch(/(?:^|\s)(?:rounded-xl|bg-muted|p-1)(?:\s|$)/);
  expect(selected.className).toContain("border-b-2");
  expect(selected.className).toContain("data-[state=active]:border-highlight");
  expect(selected.className).not.toMatch(/data-\[state=active\]:(?:bg-background|shadow-sm)/);
  act(() => root.unmount());
  host.remove();
});
