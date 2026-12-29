// @vitest-environment jsdom
// Issue #2634: adding or removing a mascot in Apps refreshes the mascot catalog, so Appearance
// lists the change without a restart. Other kinds leave the catalog alone.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AppRow, AppsPicker, EngineApi } from "@/api";
import { MascotCatalogProvider } from "@/components/agents/mascot-catalog";
import { AppsDialog } from "@/components/apps/AppsDialog";

vi.mock("@/hooks/use-mobile", () => ({ useIsMobile: () => false }));

const CATALOG = { catalogRevision: "a".repeat(64), errors: [], items: [] };

function row(id: string, kind: AppRow["kind"], label: string): AppRow {
  return {
    id: `${kind}:${id}`,
    label,
    detail: `${label} for tests.`,
    group: kind,
    kind,
    state: "available",
    publisher: "Test",
    homepage: "https://example.com",
    icon: null,
    tags: [],
    note: "",
    badges: [kind === "mascot" ? "Mascot" : "Skill"],
    preview: "",
    actions: ["add"],
  };
}

function picker(): AppsPicker {
  const rows = [row("puddle", "mascot", "Puddle"), row("notes", "skill", "Notes")];
  return {
    panel: "apps",
    kind: "picker",
    title: "Apps",
    rows,
    sections: [
      { id: "skill", title: "Skills", ids: ["skill:notes"] },
      { id: "mascot", title: "Mascots", ids: ["mascot:puddle"] },
    ],
    row_actions: [{ id: "add", label: "Add" }],
  } as AppsPicker;
}

let host: HTMLDivElement;
let root: Root;

function createApi() {
  return {
    getMascotCatalog: vi.fn().mockResolvedValue(CATALOG),
    getPanel: vi.fn().mockResolvedValue(picker()),
    panelAction: vi.fn(async (_session: string, _panel: string, _action: string, payload: { id: string }) => ({
      ok: true,
      message: `Added ${payload.id}.`,
      panel: picker(),
    })),
  };
}

async function render(api: ReturnType<typeof createApi>) {
  await act(async () => {
    root.render(
      <MascotCatalogProvider api={api as unknown as EngineApi}>
        <AppsDialog api={api as unknown as EngineApi} sessionId="session-a" open onOpenChange={() => {}} />
      </MascotCatalogProvider>,
    );
  });
  await act(async () => {});
}

async function add(label: string) {
  const button = document.body.querySelector<HTMLButtonElement>(`button[aria-label="Add ${label}"]`);
  expect(button).not.toBeNull();
  await act(async () => button!.click());
  await act(async () => {});
}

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

describe("issue 2634 Apps mascots", () => {
  it("refreshes the mascot catalog after a mascot is added", async () => {
    const api = createApi();
    await render(api);
    expect(api.getMascotCatalog).toHaveBeenCalledTimes(1);

    await add("Puddle");

    expect(api.panelAction).toHaveBeenCalledWith("session-a", "apps", "add", { id: "mascot:puddle" });
    expect(api.getMascotCatalog).toHaveBeenCalledTimes(2);
  });

  it("leaves the mascot catalog alone for other kinds", async () => {
    const api = createApi();
    await render(api);

    await add("Notes");

    expect(api.panelAction).toHaveBeenCalledWith("session-a", "apps", "add", { id: "skill:notes" });
    expect(api.getMascotCatalog).toHaveBeenCalledTimes(1);
  });
});
