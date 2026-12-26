// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const page = vi.hoisted(() => ({ phone: true }));
vi.mock("@/utils/page-route", async (original) => ({
  ...(await original<typeof import("@/utils/page-route")>()),
  inPhoneApp: () => page.phone,
}));

import { RoomComposer } from "@/components/shell/RoomComposer";
import { TooltipProvider } from "@/components/ui/tooltip";
import { imageAttachmentAdapter } from "@/image-attachment";

const TOO_LARGE = "This picture is too large to send. Choose one under 6 MB.";
const picture = (name: string, type: string, bytes: number) => new File([new Uint8Array(bytes)], name, { type });
const chosen = async (file: File) => (await imageAttachmentAdapter.add({ file })).file!;

describe("photos from the phone app are made smaller before they are sent (#2167)", () => {
  const open = vi.fn();
  let drawn: { width: number; height: number; type?: string; quality?: number } | null;

  /** What the browser finds in the file, and how large its JPEG gets. */
  function browser(width: number, height: number, jpegBytes = 700_000) {
    open.mockResolvedValue({ width, height, close: () => {} });
    HTMLCanvasElement.prototype.getContext = vi.fn(() => ({ fillRect: vi.fn(), drawImage: vi.fn() })) as never;
    HTMLCanvasElement.prototype.toBlob = function (done, type, quality) {
      drawn = { width: this.width, height: this.height, type, quality };
      done(new Blob([new Uint8Array(jpegBytes)], { type }));
    };
  }

  beforeEach(() => {
    page.phone = true;
    drawn = null;
    open.mockReset();
    vi.stubGlobal("createImageBitmap", open);
  });
  afterEach(() => vi.unstubAllGlobals());

  it("sends a large photo as a JPEG of at most 2048 px", async () => {
    browser(4032, 3024);
    const sent = await chosen(picture("IMG_0042.HEIC", "image/heic", 5_000_000));
    expect(drawn).toEqual({ width: 2048, height: 1536, type: "image/jpeg", quality: 0.85 });
    expect([sent.name, sent.type, sent.size]).toEqual(["IMG_0042.jpg", "image/jpeg", 700_000]);
  });

  it("keeps the rotation of a photo", async () => {
    browser(3024, 4032);
    await chosen(picture("portrait.jpg", "image/jpeg", 5_000_000));
    expect(open).toHaveBeenCalledWith(expect.any(File), { imageOrientation: "from-image" });
    expect(drawn).toMatchObject({ width: 1536, height: 2048 });
  });

  it("sends a small screenshot as it is", async () => {
    browser(1179, 1700);
    const file = picture("screenshot.png", "image/png", 400_000);
    expect(await chosen(file)).toBe(file);
    expect(drawn).toBeNull();
  });

  it("never changes a GIF", async () => {
    const file = picture("party.gif", "image/gif", 4_000_000);
    expect(await chosen(file)).toBe(file);
    expect(open).not.toHaveBeenCalled();
  });

  it("sends a picture it cannot open as it is, and refuses one that stays too large", async () => {
    open.mockRejectedValue(new Error("unknown format"));
    const file = picture("odd.tiff", "image/tiff", 2_000_000);
    expect(await chosen(file)).toBe(file);
    await expect(chosen(picture("huge.tiff", "image/tiff", 6_000_001))).rejects.toThrow(TOO_LARGE);
  });

  it("leaves pictures alone on a computer", async () => {
    page.phone = false;
    const file = picture("poster.png", "image/png", 9_000_000);
    expect(await chosen(file)).toBe(file);
    expect(open).not.toHaveBeenCalled();
  });

  describe("in the message box", () => {
    let host: HTMLDivElement;
    let root: Root;
    beforeEach(async () => {
      (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
      vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
      URL.createObjectURL = vi.fn(() => "blob:picture");
      URL.revokeObjectURL = vi.fn();
      vi.spyOn(console, "error").mockImplementation(() => {}); // the library logs a refused picture
      browser(800, 600);
      host = document.createElement("div");
      document.body.append(host);
      root = createRoot(host);
      await act(async () => root.render(<TooltipProvider><RoomComposer ready images leading={null} onSend={vi.fn()} /></TooltipProvider>));
    });
    afterEach(async () => {
      await act(async () => root.unmount());
      host.remove();
      vi.restoreAllMocks();
    });
    const box = () => host.querySelector("textarea")!;
    const pictures = () => host.querySelectorAll(".aui-attachment-tile").length;
    const paste = (file: File) => act(async () => {
      box().dispatchEvent(Object.assign(new Event("paste", { bubbles: true, cancelable: true }), { clipboardData: { files: [file] } }));
    });

    it("says that a picture is too large, and keeps the text and the other pictures", async () => {
      await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(box(), "What is this?");
        box().dispatchEvent(new Event("input", { bubbles: true }));
      });
      await paste(picture("first.png", "image/png", 1000));
      expect(pictures()).toBe(1);
      const draft = box().value;
      expect(draft).toContain("What is this?");

      await paste(picture("long.gif", "image/gif", 7_000_000));
      expect(host.querySelector("[role=alert]")?.textContent).toBe(TOO_LARGE);
      expect([box().value, pictures()]).toEqual([draft, 1]);

      await paste(picture("second.png", "image/png", 1000));
      expect(host.querySelector("[role=alert]")).toBeNull();
      expect(pictures()).toBe(2);
    });
  });
});
