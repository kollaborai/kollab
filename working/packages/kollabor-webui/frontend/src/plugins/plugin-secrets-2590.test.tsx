// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PluginSecrets } from "./settings";

const flush = async () => { await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); }); };

function fakeApi(saved: boolean) {
  const calls: { path: string; init?: RequestInit }[] = [];
  const api = {
    json: vi.fn(async (path: string, init?: RequestInit) => {
      calls.push({ path, init });
      if (path === "/plugins/demo/secrets" && !init) return [{ name: "DEMO_TOKEN", saved }];
      return { name: "DEMO_TOKEN", saved: true };
    }),
  };
  return { api, calls };
}

async function mount(saved: boolean) {
  const { api, calls } = fakeApi(saved);
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => { root.render(<PluginSecrets api={api as never} id="demo" onSaved={async () => {}} />); });
  await flush();
  return { host, calls, root };
}

afterEach(() => { document.body.innerHTML = ""; });

describe("plugin secrets in Settings > Plugins (#2590)", () => {
  it("shows Not Saved with a hidden field for a granted secret", async () => {
    const { host } = await mount(false);
    expect(host.textContent).toContain("DEMO_TOKEN");
    expect(host.textContent).toContain("Not Saved");
    const input = host.querySelector("input") as HTMLInputElement;
    expect(input.type).toBe("password");
    expect(input.autocomplete).toBe("new-password");
  });

  it("saves the typed value with PUT and clears the field", async () => {
    const { host, calls } = await mount(false);
    const input = host.querySelector("input") as HTMLInputElement;
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
      setter.call(input, "test-value-not-real");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    const save = [...host.querySelectorAll("button")].find((button) => button.textContent === "Save")!;
    await act(async () => { save.click(); });
    await flush();
    const put = calls.find((call) => call.init?.method === "PUT")!;
    expect(put.path).toBe("/plugins/demo/secrets/DEMO_TOKEN");
    expect(JSON.parse(String(put.init?.body))).toEqual({ value: "test-value-not-real" });
    expect(host.textContent).not.toContain("test-value-not-real");
  });

  it("shows Saved and a Replace button once stored", async () => {
    const { host } = await mount(true);
    expect(host.textContent).toContain("Saved");
    expect(host.textContent).not.toContain("Not Saved");
    expect(host.querySelector("input")).toBeNull();
    expect([...host.querySelectorAll("button")].some((button) => button.textContent === "Replace")).toBe(true);
  });
});
