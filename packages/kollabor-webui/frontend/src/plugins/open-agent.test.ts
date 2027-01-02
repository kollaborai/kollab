import { expect, it, vi } from "vitest";
import type { Session } from "@/api";
import { waitForPluginAgent } from "./open-agent";

const row = (session_id: string, plugin_session?: string) => ({ session_id, plugin_session }) as Session;

it("waits until a just started agent is in the list and opens its own chat", async () => {
  const list = vi.fn<() => Promise<Session[]>>()
    .mockResolvedValueOnce([row("other")])
    .mockRejectedValueOnce(new Error("restarting"))
    .mockResolvedValue([row("other"), row("coral", "plugin-1")]);
  expect(await waitForPluginAgent("plugin-1", list, () => true, 1_000, 1)).toBe("coral");
  expect(list).toHaveBeenCalledTimes(3);
});

it("opens an agent that is listed under the given id", async () => {
  expect(await waitForPluginAgent("coral", async () => [row("coral")], () => true, 1_000, 1)).toBe("coral");
});

it("gives up when the agent never shows up", async () => {
  expect(await waitForPluginAgent("plugin-1", async () => [], () => true, 10, 1)).toBeNull();
});

it("stops as soon as the person opens something else", async () => {
  const list = vi.fn(async () => [] as Session[]);
  expect(await waitForPluginAgent("plugin-1", list, () => list.mock.calls.length < 2, 5_000, 1)).toBeNull();
  expect(list).toHaveBeenCalledTimes(2);
});
