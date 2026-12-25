// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { McpSettings } from "@/components/panels/McpSettings";

let element: HTMLDivElement;
let root: ReturnType<typeof createRoot>;
beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  element = document.createElement("div"); document.body.append(element); root = createRoot(element);
});
afterEach(async () => { await act(async () => root.unmount()); element.remove(); });

const button = (name: string) => [...element.querySelectorAll("button")].find((item) => item.textContent === name)!;
const enter = async (name: string, value: string) => {
  const input = element.querySelector<HTMLInputElement>(`input[name=${name}]`)!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
};

it("saves a registered client for the selected server without displaying its secret", async () => {
  const revision = "a".repeat(64);
  const api = {
    listMcpServers: vi.fn().mockResolvedValue({ servers: { docs: {
      type: "http", url: "https://resource.example/mcp", connection_revision: revision,
    } } }),
    setMcpClientRegistration: vi.fn().mockResolvedValue({ ok: true }),
  } as unknown as EngineApi;
  await act(async () => root.render(<McpSettings api={api} />));
  await act(async () => button("Edit").click());
  await act(async () => button("Set up client registration").click());
  await enter("registration-issuer", "https://issuer.example/auth");
  await enter("registration-client-id", "client-id");
  await enter("registration-secret", "fixture-secret");
  await act(async () => button("Save client registration").click());
  expect(api.setMcpClientRegistration).toHaveBeenCalledWith("docs", {
    revision, issuer: "https://issuer.example/auth", client_id: "client-id",
    client_secret: "fixture-secret", token_endpoint_auth_method: "client_secret_basic",
  });
  expect(element.textContent).not.toContain("fixture-secret");
  expect(element.querySelector("input[name=registration-secret]")).toBeNull();
});

it("does not offer registration editing for a read-only or local server", async () => {
  const api = { listMcpServers: vi.fn().mockResolvedValue({ servers: { local: {
    type: "stdio", command: "node server.js",
  } } }) } as unknown as EngineApi;
  await act(async () => root.render(<McpSettings api={api} />));
  await act(async () => button("Edit").click());
  expect(element.textContent).not.toContain("Set up client registration");
  await act(async () => root.render(<McpSettings api={api} readOnly />));
  expect(element.querySelector("input[name=registration-secret]")).toBeNull();
});
