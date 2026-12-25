// @vitest-environment jsdom
// Regression for #1798: once a PhoneLink load error is on screen, a later transport
// state must not repaint over it, or the error and its Try Again button disappear.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

type FakeTransport = { onState: (state: string, code?: string) => void };

const fake = vi.hoisted(() => ({
  transport: null as FakeTransport | null,
  connect: async (): Promise<void> => undefined,
  fetch: async (_path: string): Promise<Response> => new Response("{}"),
}));

vi.mock("../src/phonelink/phone-transport", () => ({
  phoneIdentity: async () => ({ host: "computer.test" }),
  hostFingerprint: async () => "AB12 CD34",
  PhoneTransport: class {
    onState: (state: string, code?: string) => void;

    constructor(_identity: unknown, onState: (state: string, code?: string) => void) {
      this.onState = onState;
      fake.transport = this;
    }

    connect() {
      return fake.connect();
    }

    fetch(path: string) {
      return fake.fetch(path);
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
  appRelink: () => null,
}));

const shellText = () => document.getElementById("kollab-phone-shell")?.textContent ?? "";
const hasTryAgain = () =>
  Array.from(document.querySelectorAll("button")).some((button) => button.textContent === "Try Again");

async function boot(): Promise<FakeTransport> {
  document.body.innerHTML = '<div id="kollab-phone-shell"></div>';
  vi.resetModules();
  fake.transport = null;
  await import("../src/phonelink/loader/main");
  await vi.waitFor(() => expect(fake.transport).not.toBeNull());
  return fake.transport as FakeTransport;
}

beforeEach(() => {
  fake.connect = async () => undefined;
  fake.fetch = async () => new Response(JSON.stringify({ bundle: "b1", serial: 1, files: [] }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("PhoneLink loader keeps a failure on screen", () => {
  it.each(["connecting", "offline", "approval"])(
    "keeps the load error and Try Again when the transport later reports %s",
    async (state) => {
      fake.connect = async () => {
        throw new Error("Your computer did not answer.");
      };
      const transport = await boot();
      await vi.waitFor(() => expect(shellText()).toContain("Your computer did not answer."));

      transport.onState(state);

      expect(shellText()).toContain("Your computer did not answer.");
      expect(shellText()).not.toContain("Connecting to your Kollab computer");
      expect(hasTryAgain()).toBe(true);
    },
  );

  it("keeps a render failure when the transport reports offline after the app started", async () => {
    vi.stubGlobal("DecompressionStream", undefined);
    const transport = await boot();
    await vi.waitFor(() => expect(shellText()).toContain("This browser is too old to open Kollab."));

    transport.onState("offline");

    expect(shellText()).toContain("This browser is too old to open Kollab.");
    expect(hasTryAgain()).toBe(true);
  });
});
