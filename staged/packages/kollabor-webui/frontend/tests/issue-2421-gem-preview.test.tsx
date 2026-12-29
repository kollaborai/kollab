// @vitest-environment jsdom
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { AgentAppearance } from "@/components/gems/GemStudio";

it("keeps the appearance preview pinned within the option scroller on narrow screens", () => {
  const markup = renderToStaticMarkup(
    <AgentAppearance agents={[{ name: "sapphire" }]} focus={{ gem: "sapphire" }} onDone={() => {}} />,
  );
  const document = new DOMParser().parseFromString(markup, "text/html");
  const stage = document.querySelector("section");
  expect(stage).not.toBeNull();
  expect(stage!.classList.contains("sticky")).toBe(true);
  expect(stage!.classList.contains("top-0")).toBe(true);
  expect(stage!.classList.contains("lg:static")).toBe(true);
  expect(stage!.parentElement!.classList.contains("overflow-y-auto")).toBe(true);
  expect(stage!.parentElement!.querySelector("aside")).not.toBeNull();
});
