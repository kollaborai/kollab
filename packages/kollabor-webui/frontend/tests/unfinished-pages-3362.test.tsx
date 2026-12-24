// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EngineApi } from "../src/api";
import { GalleryView } from "../src/components/media/gallery-view";
import { AgentPlugins } from "../src/components/panels/AgentMcpServers";
import { AgentTypeAssignment } from "../src/components/panels/AgentTypeAssignment";
import { demoFixture } from "../src/phonelink/demo/fixture";
import { DemoTransport } from "../src/phonelink/demo/transport";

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
  vi.unstubAllGlobals();
});

describe("pages that read as unfinished (#3362)", () => {
  it("the demo answers for the sample agent's type", async () => {
    await act(async () => root.render(
      <AgentTypeAssignment api={new EngineApi(origin)} agent={agent!} agentName="Builder" workspace={workspace!} />,
    ));
    await vi.waitFor(() => expect(demo.fixtureFetches.length).toBeGreaterThan(1));
    await act(async () => {});
    expect(host.querySelector('[role="alert"]')).toBeNull();
    expect(host.textContent).not.toContain("Try Again");
    expect(demo.unhandledFetches).toEqual([]);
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
