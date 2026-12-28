// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

type FakeTransport = { onState: (state: string, code?: string) => void; trouble: "relay" | "computer" | "pairing" | "expired" | null; relayHost: string };
const fake = vi.hoisted(() => ({ transport: null as FakeTransport | null }));

vi.mock("../src/phonelink/phone-transport", () => ({
  phoneIdentity: async () => ({ host: "computer.test", approved: true }),
  hostFingerprint: async () => "AB12 CD34",
  PhoneTransport: class {
    trouble = null;
    relayHost = "kollabor.ai";
    onState: FakeTransport["onState"];
    constructor(_identity: unknown, onState: FakeTransport["onState"]) {
      this.onState = onState;
      fake.transport = this;
    }
    connect() {
      return new Promise(() => {});
    }
    installFetch() {}
    reportDiagnostic() {}
    wake() {}
    callPacket() {}
  },
}));

const NO_INTERNET = "No internet on this phone.";
const RELAY = "Can't reach kollabor.ai. Trying again…";
const COMPUTER = "Your computer is offline or asleep.";

describe("the phone app says what has no connection (#2173)", () => {
  const online = vi.fn();
  const shell = () => document.getElementById("kollab-phone-shell")!;
  const app = () => document.getElementById("root")!;
  const says = () => shell().querySelector("[role=status]")?.textContent ?? "";
  const buttons = () => [...shell().querySelectorAll("button")].map((button) => button.textContent);

  /** One failed try, as the transport reports it. */
  function fails(trouble: FakeTransport["trouble"]) {
    fake.transport!.trouble = trouble;
    fake.transport!.onState("offline");
  }
  function internet(on: boolean) {
    online.mockReturnValue(on);
    window.dispatchEvent(new Event(on ? "online" : "offline"));
  }
  async function openChat() {
    fake.transport!.trouble = null;
    fake.transport!.onState("connected");
    await vi.waitFor(() => expect(app().hidden).toBe(false));
    expect(shell().textContent).toBe("");
  }

  beforeEach(async () => {
    vi.stubGlobal("__KOLLAB_STORE_BUILD__", true);
    vi.spyOn(navigator, "onLine", "get").mockImplementation(online);
    online.mockReturnValue(true);
    document.body.innerHTML = '<div id="kollab-phone-shell"></div><div id="root"></div>';
    // The bundled app: its styles load, and it draws as soon as its script is there.
    const append = document.head.append.bind(document.head);
    vi.spyOn(document.head, "append").mockImplementation((...nodes) => {
      for (const node of nodes) {
        if (!(node instanceof HTMLScriptElement || node instanceof HTMLLinkElement)) {
          append(node);
          continue;
        }
        if (node instanceof HTMLScriptElement) app().append(document.createElement("main"));
        node.onload?.(new Event("load"));
      }
    });
    vi.resetModules();
    await import("../src/phonelink/loader/main");
    await vi.waitFor(() => expect(says()).toBe("Connecting to your Kollab computer…"));
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    document.body.innerHTML = "";
  });

  it.each([
    [NO_INTERNET, false, "relay"],
    [RELAY, true, "relay"],
    [COMPUTER, true, "computer"],
  ] as const)("%s", async (text, on, trouble) => {
    online.mockReturnValue(on);
    fails(trouble);
    expect(says()).toBe(text);
    expect(buttons()).toContain("Unpair This Phone");
    // The next try does not wipe the text and its buttons.
    fake.transport!.onState("connecting");
    expect(says()).toBe(text);

    online.mockReturnValue(true);
    await openChat();
    online.mockReturnValue(on);
    fails(trouble);
    expect(says()).toBe(text);
    expect(app().hidden).toBe(false);
    fake.transport!.onState("connecting");
    expect(says()).toBe(text);
  });

  it("never says it reconnects when no other try follows", () => {
    fails("pairing");
    expect(says()).toBe("This phone's pairing no longer works. Unpair it, then pair it again.");
    expect(buttons()).toContain("Unpair This Phone");
    fails("expired");
    expect(says()).toBe("This QR code expired before approval. Create a new one on your computer.");
  });

  it("names a relay that people run themselves", () => {
    fake.transport!.relayHost = "relay.example.com";
    fails("relay");
    expect(says()).toBe("Can't reach relay.example.com. Trying again…");
  });

  it("links to the status page only when kollabor.ai does not answer (#3528)", async () => {
    const links = () => [...shell().querySelectorAll("a")].map((link) => `${link.textContent} ${link.href} ${link.target}`);
    const page = ["See Status https://kollaborai.github.io/status/ _blank"];
    const cases = async () => {
      fails("relay");
      expect(links()).toEqual(page);
      online.mockReturnValue(false);
      fails("relay");
      expect(links()).toEqual([]);
      online.mockReturnValue(true);
      fails("computer");
      expect(links()).toEqual([]);
      fake.transport!.relayHost = "relay.example.com";
      fails("relay");
      expect(links()).toEqual([]);
      fake.transport!.relayHost = "kollabor.ai";
    };
    await cases(); // the start screen
    await openChat();
    await cases(); // the line under a chat
  });

  it("follows from one case to the next, and the line goes away with the connection", async () => {
    await openChat();
    fails(null);
    expect(says()).toBe("Reconnecting to your computer…");
    fails("relay");
    expect(says()).toBe(RELAY);
    fails("computer");
    expect(says()).toBe(COMPUTER);
    fake.transport!.onState("connected");
    expect(shell().textContent).toBe("");
  });

  it("notices at once that the internet of the phone goes and comes back", async () => {
    await openChat();
    internet(false);
    expect(says()).toBe(NO_INTERNET);
    internet(true);
    expect(shell().textContent).toBe("");

    fails("relay");
    internet(false);
    expect(says()).toBe(NO_INTERNET);
    internet(true);
    expect(says()).toBe(RELAY);
  });

  it("keeps the pairing code on the screen", () => {
    fake.transport!.onState("approval", "PAIR-CODE");
    internet(false);
    internet(true);
    expect(shell().textContent).toContain("PAIR-CODE");
  });
});
