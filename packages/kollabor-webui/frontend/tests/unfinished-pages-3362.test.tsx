// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EngineApi } from "../src/api";
import { GitPanel } from "../src/components/code/git/GitPanel";
import { GalleryView } from "../src/components/media/gallery-view";
import { AgentPlugins } from "../src/components/panels/AgentMcpServers";
import { AgentSkills } from "../src/components/panels/AgentSkills";
import { AgentTools } from "../src/components/panels/AgentTools";
import { AgentTypeAssignment } from "../src/components/panels/AgentTypeAssignment";
import { PanelHost } from "../src/components/panels/PanelHost";
import { APP_SETTINGS_TABS } from "../src/components/panels/panel-model";
import { createTerminalSocket } from "../src/components/terminal/terminal-http-socket";
import { demoFixture } from "../src/phonelink/demo/fixture";
import { DemoTransport } from "../src/phonelink/demo/transport";

vi.mock("@/hooks/use-mobile", () => ({ useIsMobile: () => false }));
vi.mock("@/utils/page-route", async (load) => ({ ...(await load<object>()), inStoreDemo: () => true }));

const origin = "https://store.example.test";
const { session_id: sessionId, agent, workspace } = demoFixture.session;
let demo: DemoTransport;
let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  demo = new DemoTransport(origin);
  vi.stubGlobal("fetch", (input: RequestInfo | URL, init?: RequestInit) => demo.fetch(input, init));
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  demo.restore();
  vi.unstubAllGlobals();
});

describe("pages that read as unfinished (#3362)", () => {
  it.each([
    ["Agent Type", "No shared types yet.", AgentTypeAssignment],
    ["Tools", "All available tools are enabled for this agent.", AgentTools],
    ["Skills", "No skills found.", AgentSkills],
  ])("the demo answers for the sample agent's %s page", async (_name, text, Page) => {
    const names = { agentName: "Builder", displayName: "Builder" };
    await act(async () => root.render(<Page api={new EngineApi(origin)} agent={agent!} workspace={workspace!} {...names} />));
    await vi.waitFor(() => expect(host.textContent).toContain(text));
    expect(host.querySelector('[role="alert"]')).toBeNull();
    expect(demo.unhandledFetches).toEqual([]);
  });

  it.each(APP_SETTINGS_TABS.filter((page) => page.id !== "agent-types" && page.id !== "sidebar"))(
    "the demo's $label page asks for a computer instead of showing an error",
    async ({ id, label }) => {
      const ignore = () => {};
      await act(async () => root.render(
        <PanelHost api={new EngineApi(origin)} session={demoFixture.session} profiles={[]} open onOpenChange={ignore}
          tab={id} onTabChange={ignore} intent={null} onChanged={ignore} onSessionUpdated={ignore} />,
      ));
      const page = document.body.querySelector(`[role="tabpanel"][aria-label="${label}"]`);
      expect(page?.textContent).toBe(`Pair a computer to use ${label}.`);
    },
  );

  it("the demo's Terminal opens in the iPhone app, whose address is not http", async () => {
    demo.install();
    const socket = createTerminalSocket(`tauri://localhost/sessions/${sessionId}/code/terminal`, sessionId);
    const received: string[] = [];
    socket.onmessage = ({ data }) => received.push(JSON.parse(data as string).type);
    socket.onopen = () => socket.send(JSON.stringify({ type: "open", cols: 80, rows: 24 }));
    await vi.waitFor(() => expect(received).toEqual(["ready", "output"]));
  });

  it("the demo's Git page lists the sample change and opens it", async () => {
    const openDiff = vi.fn();
    await act(async () => root.render(
      <GitPanel sessionId={sessionId} workspace={workspace!} daemonNotice={{} as never} onOpenFile={vi.fn()} onOpenDiff={openDiff} />,
    ));
    await vi.waitFor(() => expect(host.textContent).toContain("reload.py"));
    await act(async () => host.querySelector<HTMLElement>('[title="src/reload.py"]')!.click());
    await vi.waitFor(() => expect(openDiff).toHaveBeenCalledWith(`${workspace}/src/reload.py`, demoFixture.git.show.content));
    for (const tab of ["Stashes", "Log"]) await act(async () => host.querySelector<HTMLElement>(`[title="${tab}"]`)!.click());
    expect(host.textContent).not.toContain("read-only");
    expect(demo.writes).toEqual([]);
  });

  it("the demo's Gallery is empty, not broken", async () => {
    await act(async () => root.render(<GalleryView api={new EngineApi(origin)} sessionId={sessionId} />));
    await vi.waitFor(() => expect(host.textContent).toContain("No artifacts yet."));
    expect(host.textContent).not.toContain("Could not load");
  });

  it("the Plugins tab says where plugins are chosen", async () => {
    await act(async () => root.render(<AgentPlugins />));
    expect(host.textContent).toBe("Agents share their plugins. Choose them in Settings > Plugins.");
  });
});
