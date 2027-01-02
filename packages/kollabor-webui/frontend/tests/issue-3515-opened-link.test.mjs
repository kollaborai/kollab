import { describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import { launchDirectory, parseInvite } from "../../../../desktop/mobile/invite.js";

const source = readFileSync(new URL("../../../../desktop/mobile/app.js", import.meta.url), "utf8").replace('import { launchDirectory, parseInvite } from "./invite.js";', "");
const invite = `https://kollabor.ai/relay/v1/phone/#${new URLSearchParams({ v: "1", id: "a".repeat(32), room: "b".repeat(64), host: "c".repeat(64), expires: "253402300799", review: "1" })}`;
function setup(paired = false, search = "", initialSession = {}, invoke = vi.fn()) {
  const listeners = {};
  const storage = (initial = {}) => { const data = new Map(Object.entries(initial)); return { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, v), removeItem: (k) => data.delete(k) }; };
  const localStorage = storage(paired ? { "kollab.phonelink.identity.v1": "saved" } : {}), sessionStorage = storage(initialSession);
  const element = () => ({ children: [], classList: { add() {}, remove() {} }, append(...nodes) { this.children.push(...nodes); }, replaceChildren(...nodes) { this.children = nodes; }, setAttribute() {} });
  const root = element(), document = { documentElement: { dataset: { storeBuild: "true" }, classList: { add() {}, remove() {} } }, getElementById: () => root, createElement: element, head: element() };
  const window = { __KOLLAB_APP__: {}, addEventListener: (name, fn) => { listeners[name] = fn; }, dispatchEvent: vi.fn(), __TAURI_INTERNALS__: { invoke } };
  const location = { search, hash: "", pathname: "/index.html", replace: vi.fn() };
  runInNewContext(source, { document, window, location, localStorage, sessionStorage, navigator: { onLine: false }, history: { replaceState: vi.fn() }, launchDirectory, parseInvite, URL, URLSearchParams, Date, CustomEvent: class { constructor(type) { this.type = type; } } });
  const opened = (link) => { sessionStorage.setItem("kollab.phone.opened-link", link); listeners["kollab:opened-link"](); };
  return { opened, text: () => root.children[0]?.children.map((child) => child.textContent).filter(Boolean) ?? [], click: (label) => root.children[0].children.find((child) => child.textContent === label).onclick(), window, localStorage, sessionStorage, location, document };
}
describe("opened phone links", () => {
  it("ignores invalid links and asks consent before opening a valid invite", async () => {
    const app = setup(), before = app.text();
    app.opened("not a pairing link"); expect(app.text()).toEqual(before);
    app.opened(invite); expect(app.text()).toContain("Where Your Messages Go");
    await app.click("Agree and Continue");
    expect(app.localStorage.getItem("kollab.phone.directory")).toBe("https://kollabor.ai/relay/v1/phone/");
    expect(app.document.head.children[0].src).toBe("./loader.js");
  });
  it("says that a code has expired instead of dropping it", async () => {
    const app = setup(); app.opened(invite.replace("253402300799&review=1", "1700000000"));
    expect(app.text()).toContain("Where Your Messages Go");
    await app.click("Agree and Continue");
    expect(app.text()).toContain("This QR code has expired. Create a new one on your computer.");
    expect(app.text()).toContain("Scan QR Code Instead");
    expect(app.localStorage.getItem("kollab.phone.directory")).toBeNull();
  });
  it("asks consent for a link that started the app, before the page could hear of it", () => {
    const app = setup(false, "", { "kollab.phone.opened-link": invite });
    expect(app.text()).toContain("Where Your Messages Go");
    expect(app.sessionStorage.getItem("kollab.phone.opened-link")).toBeNull();
  });
  it("cancels a scan that is still starting", async () => {
    let finish;
    const invoke = vi.fn((command) => command.endsWith("check_permissions")
      ? new Promise((resolve) => { finish = resolve; }) : Promise.resolve());
    const app = setup(false, "", {}, invoke);
    app.click("Pair a Computer"); app.click("Agree and Continue");
    const scan = app.click("Scan QR Code");
    app.opened(invite);
    finish({ camera: "granted" });
    await scan;
    expect(invoke).toHaveBeenCalledWith("plugin:barcode-scanner|cancel", undefined);
    expect(app.document.head.children[0].src).toBe("./loader.js");
  });
  it("forgets the invite when consent is declined", () => {
    const app = setup(); app.opened(invite); app.click("Not Now");
    app.click("Pair a Computer"); app.click("Agree and Continue");
    expect(app.text()).toContain("Scan QR Code");
    expect(app.localStorage.getItem("kollab.phone.directory")).toBeNull();
  });
  it("carries a demo invite across the reload and consumes it", () => {
    const demo = setup(false, "?demo=1"); demo.opened(invite);
    expect(demo.location.replace).toHaveBeenCalledWith("./index.html");
    const saved = demo.sessionStorage.getItem("kollab.phone.opened-link");
    const app = setup(false, "", { "kollab.phone.opened-link": saved });
    expect(app.text()).toContain("Where Your Messages Go");
    expect(app.sessionStorage.getItem("kollab.phone.opened-link")).toBeNull();
  });
  it("keeps an existing pairing and signals the app", () => {
    const app = setup(true); app.opened(invite);
    expect(app.window.__KOLLAB_APP__.keptLink).toBe(true);
    expect(app.window.dispatchEvent).toHaveBeenCalledOnce();
  });
});
