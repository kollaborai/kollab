// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { SlashCommand } from "@/api";
import type { ConnectionState } from "@/chat-store";
import { useCommandCatalog } from "@/hooks/use-command-catalog";

const voice = { commands: [{ name: "voice", description: "Voice" }] as SlashCommand[] };
const down = () => Promise.reject(new TypeError("Failed to fetch"));

describe("the command list comes back with the connection (#3532)", () => {
  const listCommands = vi.fn();
  let root: Root;
  let seen: ReturnType<typeof useCommandCatalog>;

  function Chat({ connection }: { connection: ConnectionState }) {
    seen = useCommandCatalog({ listCommands }, "chat-1", connection);
    return null;
  }
  const connect = (connection: ConnectionState) => act(async () => root.render(<Chat connection={connection} />));
  // The microphone button shows only when this list has `voice`.
  const microphone = () => seen.commands.some((command) => command.name === "voice");

  beforeEach(() => {
    (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    listCommands.mockReset();
    root = createRoot(document.createElement("div"));
  });
  afterEach(() => act(async () => root.unmount()));

  it("loads a list that failed again when the connection is back", async () => {
    listCommands.mockImplementationOnce(down).mockResolvedValue(voice);
    await connect("reconnecting");
    expect(seen.status).toBe("unavailable");
    expect(microphone()).toBe(false);

    await connect("live");
    expect(listCommands).toHaveBeenCalledTimes(2);
    expect(seen.status).toBe("ready");
    expect(microphone()).toBe(true);
  });

  it("keeps a reconnect pending through the next connecting state", async () => {
    listCommands.mockImplementationOnce(down).mockResolvedValue(voice);
    await connect("reconnecting");
    expect(seen.status).toBe("unavailable");

    await connect("connecting");
    await connect("live");
    expect(listCommands).toHaveBeenCalledTimes(2);
    expect(seen.status).toBe("ready");
    expect(microphone()).toBe(true);
  });

  it("waits for a real reconnect when the chat starts live", async () => {
    listCommands.mockImplementationOnce(down).mockResolvedValue(voice);
    await connect("live");
    expect(listCommands).toHaveBeenCalledTimes(1);
    expect(seen.status).toBe("unavailable");
    expect(microphone()).toBe(false);

    await connect("reconnecting");
    await connect("live");
    expect(listCommands).toHaveBeenCalledTimes(2);
    expect(seen.status).toBe("ready");
    expect(microphone()).toBe(true);
  });

  it("does not mistake the first live connection for a reconnect", async () => {
    listCommands.mockImplementationOnce(down).mockResolvedValue(voice);
    await connect("connecting");
    await connect("live");
    expect(listCommands).toHaveBeenCalledTimes(1);
    expect(seen.status).toBe("unavailable");
    expect(microphone()).toBe(false);

    await connect("reconnecting");
    await connect("live");
    expect(listCommands).toHaveBeenCalledTimes(2);
    expect(seen.status).toBe("ready");
    expect(microphone()).toBe(true);
  });

  it("loads it again when the failure arrives after the connection is back", async () => {
    let fail: (error: Error) => void = () => {};
    listCommands.mockImplementationOnce(() => new Promise((_, reject) => (fail = reject))).mockResolvedValue(voice);
    await connect("reconnecting");
    await connect("live");
    expect(listCommands).toHaveBeenCalledTimes(1);

    await act(async () => fail(new TypeError("Failed to fetch")));
    expect(listCommands).toHaveBeenCalledTimes(2);
    expect(microphone()).toBe(true);
  });

  it("does not load a list again that arrived", async () => {
    listCommands.mockResolvedValue(voice);
    for (const connection of ["connecting", "live", "reconnecting", "live"] as const) await connect(connection);
    expect(listCommands).toHaveBeenCalledTimes(1);
    expect(microphone()).toBe(true);
  });

  it("waits for the next reconnect when the second try fails too", async () => {
    listCommands.mockImplementation(down);
    await connect("reconnecting");
    await connect("live");
    expect(listCommands).toHaveBeenCalledTimes(2);
    await connect("live");
    expect(listCommands).toHaveBeenCalledTimes(2);

    await connect("reconnecting");
    await connect("live");
    expect(listCommands).toHaveBeenCalledTimes(3);
  });
});
