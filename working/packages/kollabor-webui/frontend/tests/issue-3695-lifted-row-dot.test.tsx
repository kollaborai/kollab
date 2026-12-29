// @vitest-environment jsdom
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { SidebarMenuItem } from "@/components/ui/sidebar";

it("switches the list dot off on the row itself: a lifted row stands outside of its list", () => {
  expect(renderToStaticMarkup(createElement(SidebarMenuItem))).toMatch(/class="[^"]*\blist-none\b/);
});
