// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { describe, expect, it, vi } from "vitest";
import { defaultComponents } from "../src/components/assistant-ui/markdown-text";

vi.mock("@/utils/page-route", () => ({ inPhoneApp: () => true }));
const Link = defaultComponents.a!;

describe("phone link address classification", () => {
  it.each([
    ["http://localhost:3000", true],
    ["https://site.localhost:443/a", true],
    ["http://127.255.1.2:3000", true],
    ["http://0.0.0.0:3000", true],
    ["http://[::]:3000", true],
    ["http://[::1]:3000", true],
    ["http://127.example.test/", false],
    ["https://example.test/", false],
    ["http://192.168.1.1/", false],
    ["http://localhost.example.test/", false],
    ["http://localhost@evil.test/", false],
    ["http://[::2]/", false],
    ["mailto:someone@example.test", false],
    ["not a URL", false],
  ])("classifies %s", async (href, local) => {
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    await act(async () => root.render(<Link href={href}>link</Link>));
    const event = new MouseEvent("click", { bubbles: true, cancelable: true });
    await act(async () => { host.querySelector("a")!.dispatchEvent(event); });
    expect(event.defaultPrevented).toBe(local);
    await act(async () => root.unmount());
    host.remove();
  });
});
