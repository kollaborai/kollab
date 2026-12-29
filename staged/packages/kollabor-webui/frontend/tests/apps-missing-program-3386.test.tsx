// @vitest-environment jsdom
// Issue #3386: an app whose program is missing says so where a tap reaches it, and offers the program's own installer.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import type { AppRow, AppsPicker, EngineApi, PanelForm } from "@/api";
import { MascotCatalogProvider } from "@/components/agents/mascot-catalog";
import { AppsDialog } from "@/components/apps/AppsDialog";
import { TooltipProvider } from "@/components/ui/tooltip";

vi.mock("@/hooks/use-mobile", () => ({ useIsMobile: () => false }));

const NO_UV = "uv is not installed on this computer.";
const NO_DOCKER = "Docker is not installed on this computer.";
const DOWNLOAD = "https://docs.docker.com/get-docker/";

function row(id: string, label: string, more: Partial<AppRow>): AppRow {
  return { id: `mcp:${id}`, label, detail: `${label} for tests.`, group: "mcp", kind: "mcp", state: "unavailable", actions: [], ...more };
}

function picker(rows: AppRow[]): AppsPicker {
  return { panel: "apps", kind: "picker", title: "Apps", rows, sections: [{ id: "mcp", title: "MCP Servers", ids: rows.map((r) => r.id) }] } as AppsPicker;
}

const TIME = row("time", "Time", { note: NO_UV });
const GITHUB = row("github", "GitHub", { note: NO_DOCKER, get: { label: "Get Docker", url: DOWNLOAD } });

let host: HTMLDivElement;
let root: Root;
let api: { getMascotCatalog: ReturnType<typeof vi.fn>; getPanel: ReturnType<typeof vi.fn>; panelAction: ReturnType<typeof vi.fn> };

beforeEach(async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  api = {
    getMascotCatalog: vi.fn().mockResolvedValue({ catalogRevision: "a".repeat(64), errors: [], items: [] }),
    getPanel: vi.fn().mockResolvedValue(picker([TIME, GITHUB])),
    panelAction: vi.fn().mockResolvedValue({ ok: true, message: "" }),
  };
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  await act(async () => {
    root.render(
      <TooltipProvider>
        <MascotCatalogProvider api={api as unknown as EngineApi}>
          <AppsDialog api={api as unknown as EngineApi} sessionId="s1" open onOpenChange={() => undefined} />
        </MascotCatalogProvider>
      </TooltipProvider>,
    );
  });
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

const named = (name: string) =>
  [...document.querySelectorAll<HTMLElement>("button, a")].find((el) => (el.getAttribute("aria-label") ?? el.textContent) === name);

it("opens the row with the reason when the greyed-out Add is pressed", async () => {
  const add = named("Add Time") as HTMLButtonElement;
  expect(add.getAttribute("aria-disabled")).toBe("true");
  expect(add.disabled).toBe(false); // a disabled button takes no tap and no focus
  expect(document.body.textContent).not.toContain(NO_UV);

  await act(async () => add.click());

  expect(document.body.textContent).toContain(NO_UV);
  expect(api.panelAction).not.toHaveBeenCalled();

  await act(async () => add.click()); // pressed again, the reason stays
  expect(document.body.textContent).toContain(NO_UV);
});

it("offers the download page of a program with an installer of its own", () => {
  const get = named("Get Docker") as HTMLAnchorElement;
  expect(get.href).toBe(DOWNLOAD);
  expect([get.target, get.rel]).toEqual(["_blank", "noopener noreferrer"]);
  expect(named("Add GitHub")).toBeUndefined();
});

it("looks again when the person comes back from the installer", async () => {
  api.getPanel.mockResolvedValue(picker([TIME, { ...GITHUB, state: "available", actions: ["add"], note: "", get: null }]));

  await act(async () => void window.dispatchEvent(new Event("focus")));

  await act(async () => named("Add GitHub")!.click());
  expect(api.panelAction).toHaveBeenCalledWith("s1", "apps", "add", { id: "mcp:github" });
});

/** The confirm step of a server from the MCP Registry, as the daemon sends it. */
const confirmForm = (runs: string, fingerprint: string, secret = false): PanelForm => ({
  panel: "apps-install",
  kind: "form",
  title: "Add Notes",
  sections: [{
    id: "s0",
    title: "Settings",
    fields: [
      { path: "_runs", label: "Runs", type: "label", value: runs, editable: false },
      { path: "TOKEN", label: "Token", type: "text_input", value: null, editable: true, secret },
    ],
  }],
  actions: [{ id: "install", label: "Add" }],
  context: { id: "registry:notes", fingerprint },
} as unknown as PanelForm);

const openForm = async (form: PanelForm) => {
  api.getPanel.mockResolvedValue(picker([{ ...GITHUB, state: "available", actions: ["add"], note: "", get: null }]));
  await act(async () => void window.dispatchEvent(new Event("focus")));
  api.panelAction.mockResolvedValueOnce({ ok: true, message: "", open: form });
  await act(async () => named("Add GitHub")!.click());
};

it("says that it is adding while the form's Add installs a program", async () => {
  await openForm(confirmForm("brew install node; npx notes", "f1"));
  let finish = (_result: unknown) => {};
  api.panelAction.mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));

  await act(async () => named("Add")!.click());

  expect((named("Adding…") as HTMLButtonElement).disabled).toBe(true);
  expect(document.body.textContent).not.toContain("Saving…");

  await act(async () => finish({ ok: true, message: "Installed Node.js. Added Notes." }));
  expect(document.body.textContent).toContain("Installed Node.js. Added Notes.");
});

const typeToken = (value: string) =>
  act(async () => {
    const token = document.querySelector<HTMLInputElement>("input:not([type=search])")!;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(token, value);
    token.dispatchEvent(new Event("input", { bubbles: true }));
  });
const refusal = "What Add runs for this server has changed. Check the command again, then Add.";

it("shows the command again when it has changed, and takes nothing along that was typed for the one before", async () => {
  await openForm(confirmForm("brew install node; npx notes", "f1"));
  await typeToken("abc");
  // The same field, but the token now lands in the command instead of the environment.
  api.panelAction.mockResolvedValueOnce({ ok: false, message: refusal, panel: confirmForm("npx notes --token {TOKEN}", "f2") });

  await act(async () => named("Add")!.click());

  expect(document.body.textContent).toContain(refusal);
  expect(document.body.textContent).toContain("npx notes --token {TOKEN}");
  expect(document.body.textContent).not.toContain("brew install node");
  expect([...document.querySelectorAll("input")].map((input) => input.value)).not.toContain("abc");

  await act(async () => named("Add")!.click());
  expect(api.panelAction).toHaveBeenLastCalledWith("s1", "apps-install", "install", {
    changes: {},
    context: { id: "registry:notes", fingerprint: "f2" },
  });
});

it("keeps what was typed when the same command could not be added", async () => {
  await openForm(confirmForm("npx notes", "f1", true));
  await typeToken("s3cret");
  api.panelAction.mockResolvedValueOnce({ ok: false, message: "Kollab could not add Notes.", panel: confirmForm("npx notes", "f1", true) });

  await act(async () => named("Add")!.click());
  await act(async () => named("Add")!.click());

  expect(api.panelAction).toHaveBeenLastCalledWith("s1", "apps-install", "install", {
    changes: { TOKEN: "s3cret" },
    context: { id: "registry:notes", fingerprint: "f1" },
  });
});

it("draws no bar over a short form, which has no search", async () => {
  await openForm(confirmForm("npx notes", "f1"));

  expect(document.querySelector('[aria-label="Search settings"]')?.closest(".sticky") ?? null).toBeNull();
});
