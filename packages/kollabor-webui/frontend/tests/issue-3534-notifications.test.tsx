// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { engineApi, type PhoneNotifications } from "@/api";
import { NotificationSettingsPanel } from "@/components/panels/NotificationSettings";
import { APP_SETTINGS_TABS, SETTINGS_TABS } from "@/components/panels/panel-model";
import { nativeNotifications, renewNotifications } from "@/phonelink/notifications";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const OFF: PhoneNotifications = { platforms: ["ios", "android"], on: false, finished: true, approval: true, show_text: true };
const PHONE = { token: "a".repeat(64), key: "a2V5" };
const DETAILS = ["When an Agent Finishes", "When an Agent Needs Approval", "Show What It Says"];

/** The computer's answer to each request, and the phone's to enable(). */
let computer: (method: string, entry: Record<string, unknown> | null) => unknown;
const native = { platform: "ios" as const, enable: vi.fn(async (): Promise<typeof PHONE | null> => PHONE) };
let sent: [string, Record<string, unknown> | null][];
let host: HTMLElement;
let root: Root;

beforeEach(() => {
  sent = [];
  computer = () => OFF;
  native.enable.mockReset().mockResolvedValue(PHONE);
  vi.spyOn(engineApi, "request").mockImplementation(async (path, init = {}) => {
    expect(path).toBe("/phonelink/notifications");
    const method = init.method ?? "GET";
    const entry = init.body ? JSON.parse(String(init.body)) as Record<string, unknown> : null;
    if (method !== "GET") sent.push([method, entry]);
    return Response.json(computer(method, entry));
  });
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  delete window.__KOLLAB_NOTIFICATIONS__;
  vi.restoreAllMocks();
});

const open = () => act(async () => root.render(<NotificationSettingsPanel api={engineApi} native={native} />));
const switches = () => Object.fromEntries([...host.querySelectorAll('[role="switch"]')].map((item) =>
  [item.getAttribute("aria-label"), item.getAttribute("aria-checked") === "true"]));
const press = (name: string) => act(async () =>
  (host.querySelector(`[aria-label="${name}"]`) as HTMLElement).click());
const problem = () => host.querySelector('[role="alert"]')?.textContent;
const failing = (method: string) => (asked: string) => {
  if (asked === method) throw new Error("offline");
  return { ...OFF, on: method === "DELETE" };
};

describe("Settings, Notifications (#3534)", () => {
  it("is off at first and shows one switch", async () => {
    await open();
    expect(switches()).toEqual({ Notifications: false });
    expect(host.textContent).toContain("Agents reach you while Kollab is closed.");
    expect(native.enable).not.toHaveBeenCalled(); // opening the page asks the person nothing
  });

  it("asks the phone, then tells the computer, then shows the other three switched on", async () => {
    await open();
    await press("Notifications");
    expect(sent).toEqual([["PUT", { platform: "ios", ...PHONE, finished: true, approval: true, show_text: true }]]);
    expect(switches()).toEqual({ Notifications: true, ...Object.fromEntries(DETAILS.map((name) => [name, true])) });
    expect(host.textContent).toContain("Off: only the agent's name and that it finished or needs approval.");
  });

  it("stays off and says where to allow it when the person says no", async () => {
    native.enable.mockResolvedValue(null);
    await open();
    await press("Notifications");
    expect(switches()).toEqual({ Notifications: false });
    expect(problem()).toBe("Notifications are off for Kollab in the iPhone's settings.");
    expect(sent).toEqual([]);
  });

  it("stays off when the phone cannot start", async () => {
    native.enable.mockRejectedValue(new Error("no route"));
    await open();
    await press("Notifications");
    expect(switches()).toEqual({ Notifications: false });
    expect(problem()).toBe("Your phone could not start notifications. Try again.");
    expect(sent).toEqual([]);
  });

  it.each([["PUT", false], ["DELETE", true]])("goes back when the computer cannot save a %s", async (method, before) => {
    computer = failing(method);
    await open();
    await press("Notifications");
    expect(switches().Notifications).toBe(before);
    expect(problem()).toBe("Your computer could not save this. Try again.");
    computer = () => ({ on: !before });
    await press("Notifications");
    expect(switches().Notifications).toBe(!before);
    expect(problem()).toBeUndefined();
  });

  it("cannot be pressed again while it saves", async () => {
    let allow = (_: typeof PHONE) => {};
    native.enable.mockReturnValue(new Promise((resolve) => { allow = resolve; }));
    await open();
    await press("Notifications");
    expect(switches()).toEqual({ Notifications: true }); // the phone's question is open: nothing is saved yet
    await press("Notifications");
    await act(async () => allow(PHONE));
    expect(sent.map(([method]) => method)).toEqual(["PUT"]);
  });

  it("switches off at the computer, without asking the phone", async () => {
    computer = () => ({ ...OFF, on: true });
    await open();
    await press("Notifications");
    expect(sent).toEqual([["DELETE", null]]);
    expect(native.enable).not.toHaveBeenCalled();
    expect(switches()).toEqual({ Notifications: false });
  });

  it.each(DETAILS)("saves %s with the phone's current token", async (name) => {
    computer = () => ({ ...OFF, on: true, approval: false });
    await open();
    const before = switches();
    await press(name);
    expect(switches()).toEqual({ ...before, [name]: !before[name] });
    const now = switches();
    expect(sent).toEqual([["PUT", {
      platform: "ios", ...PHONE, finished: now[DETAILS[0]], approval: now[DETAILS[1]], show_text: now[DETAILS[2]],
    }]]);
  });

  it.each([[[]], [["android"]]])("says what it needs when the relay reaches %j", async (platforms) => {
    computer = () => ({ ...OFF, platforms });
    await open();
    expect(host.textContent).toBe("Notifications need the relay of kollabor.ai.");
  });

  it("can try again when the computer does not answer", async () => {
    computer = failing("GET");
    await open();
    expect(problem()).toBe("Offline");
    expect(switches()).toEqual({});
    computer = () => OFF;
    await act(async () => host.querySelector("button")!.click());
    expect(problem()).toBeUndefined();
    expect(switches()).toEqual({ Notifications: false });
  });

  it("tells the owner of an older computer what to press", async () => {
    computer = () => { throw new Error("This action is available only on the computer."); };
    await open();
    expect(problem()).toBe("Open Kollab on your computer and press Update Now, then try again.");
  });

  it("is above Security and only in the phone app", () => {
    const ids = SETTINGS_TABS.map(({ id }) => id);
    expect(ids[ids.indexOf("notifications") + 1]).toBe("security");
    expect(APP_SETTINGS_TABS.map(({ id }) => id)).not.toContain("notifications");
  });
});

describe("the token at every start (#3534)", () => {
  it("does nothing in an app that cannot get notifications", async () => {
    expect(nativeNotifications()).toBeNull();
    await renewNotifications(engineApi);
    expect(engineApi.request).not.toHaveBeenCalled();
  });

  it("asks the phone nothing while they are off", async () => {
    window.__KOLLAB_NOTIFICATIONS__ = native;
    await renewNotifications(engineApi);
    expect(native.enable).not.toHaveBeenCalled();
    expect(sent).toEqual([]);
  });

  it("sends the current token and keeps the switches", async () => {
    window.__KOLLAB_NOTIFICATIONS__ = native;
    computer = () => ({ ...OFF, on: true, finished: false });
    await renewNotifications(engineApi);
    expect(sent).toEqual([["PUT", { platform: "ios", ...PHONE, finished: false, approval: true, show_text: true }]]);
  });

  it("switches off when the phone's own settings forbid them", async () => {
    window.__KOLLAB_NOTIFICATIONS__ = native;
    native.enable.mockResolvedValue(null);
    computer = () => ({ ...OFF, on: true });
    await renewNotifications(engineApi);
    expect(sent).toEqual([["DELETE", null]]);
  });
});
