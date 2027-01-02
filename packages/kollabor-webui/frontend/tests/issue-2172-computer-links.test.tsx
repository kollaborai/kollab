// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ComputerLinkContext, defaultComponents } from "../src/components/assistant-ui/markdown-text";

const mock = vi.hoisted(() => ({ phone: true, request: vi.fn() }));
vi.mock("@/utils/page-route", () => ({ inPhoneApp: () => mock.phone }));
vi.mock("@/api", () => ({ engineApi: { request: mock.request } }));

let host: HTMLDivElement;
let root: Root;
const Link = defaultComponents.a!;

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  mock.phone = true;
  mock.request.mockReset().mockResolvedValue(new Response());
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: vi.fn().mockResolvedValue(undefined) } });
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); });

async function show(href: string, remote = false) {
  await act(async () => root.render(remote ? <ComputerLinkContext.Provider value={true}><Link href={href}>link</Link></ComputerLinkContext.Provider> : <Link href={href}>link</Link>));
}
async function click(element: Element | null) {
  expect(element).not.toBeNull();
  await act(async () => { element!.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true })); });
}
function button(label: string) {
  return [...document.querySelectorAll("button")].find((element) => element.textContent?.includes(label)) ?? null;
}

describe("phone computer links", () => {
  it("opens the dialog, copies, and opens on the computer", async () => {
    await show("http://localhost:3000/hello");
    await click(host.querySelector("a"));
    expect(document.body.textContent).toContain("This address runs on your computer");
    expect(document.body.textContent).toContain("http://localhost:3000/hello");
    await click(button("Copy Link"));
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith("http://localhost:3000/hello");
    await click(button("Open on Computer"));
    expect(mock.request).toHaveBeenCalledWith("/open-on-computer", expect.objectContaining({ method: "POST", body: JSON.stringify({ url: "http://localhost:3000/hello" }) }));
    expect(document.body.textContent).toContain("Opened on your computer.");
    expect(button("Open on Computer")).toBeNull();
  });
  it("keeps the dialog and reports failure", async () => {
    mock.request.mockRejectedValue(new Error("offline"));
    await show("http://127.3.2.1:9000/");
    await click(host.querySelector("a"));
    await click(button("Open on Computer"));
    expect(document.body.textContent).toContain("Your computer could not open this address.");
    expect(button("Open on Computer")).not.toBeNull();
  });
  it("offers only copy for a chat on another computer", async () => {
    await show("http://[::1]:3000/", true);
    await click(host.querySelector("a"));
    expect(button("Copy Link")).not.toBeNull();
    expect(button("Open on Computer")).toBeNull();
  });
  it("leaves desktop and nonlocal links alone", async () => {
    mock.phone = false;
    await show("http://localhost:3000/");
    expect(host.querySelector("a")?.getAttribute("target")).toBe("_blank");
    mock.phone = true;
    await show("http://192.168.1.2:3000/");
    expect(host.querySelector("a")?.getAttribute("target")).toBe("_blank");
    expect(button("Open on Computer")).toBeNull();
  });
});
