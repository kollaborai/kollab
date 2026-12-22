import { JSDOM } from "jsdom";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { EngineApi, PanelPicker, Session } from "../src/api";
import { PickerList } from "../src/components/panels/PickerList";
import { SessionSettings } from "../src/components/panels/SessionSettings";

const sessionMarkup = renderToStaticMarkup(
  <SessionSettings
    api={{ getSessionState: async () => ({}) } as EngineApi}
    session={{ session_id: "session-123" } as Session}
    profiles={[]}
    onSessionUpdated={() => {}}
  />,
);

const pickerMarkup = renderToStaticMarkup(
  <PickerList
    panel={{
      panel: "loadouts",
      title: "Loadouts",
      kind: "picker",
      rows: [{ id: "agent-one", label: "Agent One", group: "ACP Agents", detail: "npx install agent-one" }],
      row_actions: [{ id: "install", label: "Install" }],
    } satisfies PanelPicker}
    busy={false}
    onRowAction={() => {}}
    onToolbarAction={() => {}}
    onControlChange={() => {}}
    draft={{}}
    onDraftChange={() => {}}
  />,
);

function elementsWithText(root: ParentNode, text: string): Element[] {
  return Array.from(root.querySelectorAll("*")).filter(
    (element) => element.textContent?.trim() === text,
  );
}

describe("settings design (#1676, round 8)", () => {
  it("renders the Session page info grid and session value in the design style", () => {
    const document = new JSDOM(sessionMarkup).window.document;
    const sessionValue = elementsWithText(document, "session-123").find(
      (element) => element.tagName === "SPAN",
    );
    expect(sessionValue).toBeDefined();
    expect(sessionValue?.classList.contains("font-mono")).toBe(false);

    const infoGrid = Array.from(document.querySelectorAll("div")).find(
      (element) => element.textContent?.includes("session-123") && element.className.includes("grid-cols-[6rem"),
    );
    expect(infoGrid?.className).toContain("gap-x-3");
    expect(infoGrid?.className).toContain("rounded-xl");
    expect(infoGrid?.className).toContain("bg-foreground/[0.035]");
  });

  it("renders picker rows inside one list surface with actions beside the name", () => {
    const document = new JSDOM(pickerMarkup).window.document;
    const rowName = elementsWithText(document, "Agent One").find(
      (element) => element.tagName === "SPAN",
    );
    const action = document.querySelector("button[aria-label='Install Agent One']");
    expect(rowName).toBeDefined();
    expect(action).not.toBeNull();

    const list = rowName?.closest("li")?.parentElement;
    expect(list?.tagName).toBe("UL");
    expect(list?.className).toContain("bg-foreground/[0.035]");

    let common = rowName?.parentElement ?? null;
    while (common && !common.contains(action)) common = common.parentElement;
    expect(common?.className).toContain("flex");
    expect(common?.contains(action)).toBe(true);
  });
});
