// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { RoomComposer } from "@/components/shell/RoomComposer";
import { TooltipProvider } from "@/components/ui/tooltip";

const ANDROID = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/131.0 Mobile Safari/537.36";
const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148";

describe("the paperclip takes a photo in the Android app (#3533)", () => {
  let host: HTMLDivElement;
  let root: Root;
  let opened: HTMLInputElement[];

  async function openApp(userAgent: string, storeApp = true) {
    vi.stubGlobal("__KOLLAB_STORE_BUILD__", storeApp);
    vi.spyOn(navigator, "userAgent", "get").mockReturnValue(userAgent);
    await act(async () => root.render(<TooltipProvider><RoomComposer ready images leading={null} onSend={vi.fn()} /></TooltipProvider>));
  }
  const paperclip = () => host.querySelector<HTMLButtonElement>('button[aria-label="Add Attachment"]')!;
  const entries = () => [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')];
  const tapPaperclip = () => act(async () => {
    paperclip().dispatchEvent(new MouseEvent("pointerdown", { bubbles: true, button: 0 }));
    paperclip().click();
  });
  const choose = (name: string) => act(async () => entries().find((entry) => entry.textContent === name)!.click());

  beforeEach(() => {
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
    Element.prototype.scrollIntoView = vi.fn();
    Element.prototype.hasPointerCapture = vi.fn(() => false);
    URL.createObjectURL = vi.fn(() => "blob:picture");
    URL.revokeObjectURL = vi.fn();
    opened = [];
    vi.spyOn(HTMLInputElement.prototype, "click").mockImplementation(function (this: HTMLInputElement) {
      if (this.type === "file") opened.push(this);
    });
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
  });
  afterEach(async () => {
    await act(async () => root.unmount());
    document.body.innerHTML = "";
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("asks where the photo comes from", async () => {
    await openApp(ANDROID);
    await tapPaperclip();
    expect(entries().map((entry) => entry.textContent)).toEqual(["Photo Library", "Take Photo"]);
    expect(opened).toEqual([]);
  });

  it("opens the camera, and the photo lands above the message box", async () => {
    await openApp(ANDROID);
    await tapPaperclip();
    await choose("Take Photo");
    expect(opened.map((input) => [input.accept, input.getAttribute("capture"), input.isConnected])).toEqual([["image/*", "environment", true]]);

    Object.defineProperty(opened[0], "files", { value: [new File([new Uint8Array(20)], "JPEG_1.jpg", { type: "image/jpeg" })] });
    await act(async () => { opened[0].dispatchEvent(new Event("change")); });
    await vi.waitFor(() => expect(host.querySelectorAll(".aui-attachment-tile")).toHaveLength(1));
    expect(opened[0].isConnected).toBe(false);
  });

  it("shows no hover text over the photo", async () => {
    await openApp(ANDROID);
    await tapPaperclip();
    await choose("Take Photo");
    await vi.waitFor(() => expect(entries()).toEqual([]));
    await act(async () => { await new Promise((done) => setTimeout(done, 50)); });
    expect(document.querySelector('[data-slot="tooltip-content"]')).toBeNull();
  });

  it("keeps its remove button small on a touch screen, so the photo can be seen", async () => {
    await openApp(ANDROID);
    await tapPaperclip();
    await choose("Take Photo");
    Object.defineProperty(opened[0], "files", { value: [new File([new Uint8Array(20)], "JPEG_1.jpg", { type: "image/jpeg" })] });
    await act(async () => { opened[0].dispatchEvent(new Event("change")); });
    const remove = await vi.waitFor(() => host.querySelector(".aui-attachment-tile-remove")!);
    // Icon buttons grow to 44 px on a touch screen. The photo is 56 px wide, so only the touch area grows here.
    expect(remove.classList).not.toContain("pointer-coarse:size-11");
    expect(remove.classList).toContain("pointer-coarse:after:-inset-3");
  });

  it("leaves nothing behind when no photo was taken", async () => {
    await openApp(ANDROID);
    await tapPaperclip();
    await choose("Take Photo");
    await act(async () => { opened[0].dispatchEvent(new Event("cancel")); });
    expect(opened[0].isConnected).toBe(false);
    expect(host.querySelectorAll(".aui-attachment-tile")).toHaveLength(0);
  });

  it("opens the photo library without the camera", async () => {
    await openApp(ANDROID);
    await tapPaperclip();
    await choose("Photo Library");
    expect(opened.map((input) => input.getAttribute("capture"))).toEqual([null]);
  });

  it.each([["an iPhone", IPHONE, true], ["a browser on Android", ANDROID, false]])("opens the picker at once on %s, which has the camera in it", async (_name, userAgent, storeApp) => {
    await openApp(userAgent, storeApp);
    await tapPaperclip();
    expect(entries()).toEqual([]);
    expect(opened).toHaveLength(1);
  });
});
