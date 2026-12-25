// @vitest-environment jsdom
// Regression for #1967: a phone whose link was removed on the computer opens its saved
// copy of the app and waits on "Reconnecting to your computer…" forever. Inside the
// Kollab phone app that bar must offer the app's own link screen, so the phone can scan
// a new QR code without being reinstalled.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

type FakeTransport = { onState: (state: string, code?: string) => void };

const fake = vi.hoisted(() => ({
  transport: null as FakeTransport | null,
  relink: null as (() => void) | null,
}));

vi.mock("../src/phonelink/phone-transport", () => ({
  phoneIdentity: async () => ({ host: "computer.test", approved: true }),
  hostFingerprint: async () => "AB12 CD34",
  PhoneTransport: class {
    onState: (state: string, code?: string) => void;

    constructor(_identity: unknown, onState: (state: string, code?: string) => void) {
      this.onState = onState;
      fake.transport = this;
    }

    // The computer never answers: it is off, or it no longer knows this phone.
    async connect() {
      throw new Error("Your computer did not answer.");
    }

    installFetch() {
      return () => undefined;
    }

    reportDiagnostic() {}

    callPacket() {
      return Promise.resolve({});
    }
  },
}));

vi.mock("../src/phonelink/app-verify", () => ({
  AppRefused: class AppRefused extends Error {},
  verifyManifest: async (manifest: unknown) => manifest,
  verifyFile: async () => undefined,
}));

vi.mock("../src/phonelink/loader/app-shell", () => ({
  appRelink: () => fake.relink,
}));

/** An IndexedDB that already holds the app copy this phone verified on an earlier launch. */
function savedCopy() {
  const request = <T,>(result: T) => {
    const pending: { result: T; onsuccess?: () => void } = { result };
    queueMicrotask(() => pending.onsuccess?.());
    return pending;
  };
  const copy = {
    host: "computer.test",
    manifest: {
      protocol: "kollab-phonelink-app/1",
      bundle: "c".repeat(64),
      serial: 1,
      host: "a".repeat(64),
      signature: "b".repeat(128),
      // The signed app lists a lazy chunk that has not been downloaded yet.
      files: [
        { name: "phone-app.js.gz", sha256: "0".repeat(64), size: 1 },
        { name: "phone-app.css", sha256: "0".repeat(64), size: 1 },
        { name: "CodeView-A1b2.js", sha256: "0".repeat(64), size: 1 },
      ],
    },
    files: {
      "phone-app.js.gz": new Uint8Array([1]),
      "phone-app.css": new Uint8Array([2]),
    },
  };
  const store = { get: () => request(copy), put: () => request(undefined) };
  return { open: () => request({ transaction: () => ({ objectStore: () => store }) }) };
}

const shell = () => document.getElementById("kollab-phone-shell")!;
const scanButton = () =>
  Array.from(shell().querySelectorAll("button")).find(
    (button) => button.textContent === "Scan QR Code",
  );

async function bootOffline(): Promise<FakeTransport> {
  document.body.innerHTML = '<div id="kollab-phone-shell"></div>';
  vi.resetModules();
  fake.transport = null;
  await import("../src/phonelink/loader/main");
  await vi.waitFor(() => expect(shell().textContent).toContain("Reconnecting to your computer"));
  return fake.transport as unknown as FakeTransport;
}

beforeEach(() => {
  fake.relink = null;
  vi.stubGlobal("indexedDB", savedCopy());
  // The saved app never finishes starting here, so the reconnect bar stays on screen.
  vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:phone-app");
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
  vi.spyOn(document.head, "append").mockImplementation((...nodes) => {
    for (const node of nodes) {
      if (node instanceof Node && !(node instanceof HTMLScriptElement)) document.head.appendChild(node);
    }
  });
  vi.stubGlobal(
    "Blob",
    class {
      stream() {
        return { pipeThrough: () => new ReadableStream() };
      }
    },
  );
  vi.stubGlobal("DecompressionStream", class {});
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  document.body.innerHTML = "";
});

describe("PhoneLink reconnect bar offers a new link inside the phone app", () => {
  it("shows Scan QR Code when the saved app opens without the computer", async () => {
    fake.relink = vi.fn();
    await bootOffline();

    const scan = scanButton();
    expect(scan).toBeDefined();
    scan?.click();
    expect(fake.relink).toHaveBeenCalledTimes(1);
  });

  it.each(["offline", "connecting"])(
    "keeps Scan QR Code when the transport later reports %s",
    async (state) => {
      fake.relink = vi.fn();
      const transport = await bootOffline();

      transport.onState(state);

      expect(shell().textContent).toContain("Reconnecting to your computer");
      expect(scanButton()).toBeDefined();
    },
  );

  it("removes the bar and its button once the computer answers", async () => {
    fake.relink = vi.fn();
    const transport = await bootOffline();

    transport.onState("connected");

    expect(shell().textContent).toBe("");
    expect(scanButton()).toBeUndefined();
  });

  it("shows no button in a browser, where the camera scans a new QR code", async () => {
    await bootOffline();

    expect(scanButton()).toBeUndefined();
  });

  it("keeps the wait message announced as a status", async () => {
    fake.relink = vi.fn();
    await bootOffline();

    const status = shell().querySelector('[role="status"]');
    expect(status?.textContent).toContain("Reconnecting to your computer");
  });
});
