import { useEffect, useRef, useState } from "react";

import { ApiError, DEFAULT_SLASH_COMMANDS, type EngineApi, type SlashCommand } from "@/api";
import type { ConnectionState } from "@/chat-store";

const welcomeCommand = DEFAULT_SLASH_COMMANDS.find((command) => command.name === "welcome");
const onlyWelcome = welcomeCommand ? [welcomeCommand] : [];

type CommandCatalog = {
  sessionId: string;
  status: "loading" | "ready" | "empty" | "unavailable" | "fallback";
  commands: SlashCommand[];
  /** How often a dropped connection came back when this list was asked for. */
  connects: number;
};

/** The slash commands of one chat. A list that failed is asked for again once the chat's connection has come up since. */
export function useCommandCatalog(api: Pick<EngineApi, "listCommands">, sessionId: string, connection: ConnectionState) {
  const [catalog, setCatalog] = useState<CommandCatalog>({ sessionId: "", status: "loading", commands: [], connects: 0 });
  const [retries, setRetries] = useState(0);
  const [connects, setConnects] = useState(0);
  const previousConnection = useRef(connection);

  useEffect(() => {
    const connectionRecovered = previousConnection.current === "reconnecting" ||
      previousConnection.current === "failed" || previousConnection.current === "outdated";
    if (connection === "live" && connectionRecovered) {
      setConnects((count) => count + 1);
    }
    previousConnection.current = connection;
  }, [connection]);

  useEffect(() => {
    let mounted = true;
    const show = (status: CommandCatalog["status"], commands: SlashCommand[] = []) => {
      if (mounted) setCatalog({ sessionId, status, commands, connects });
    };
    show("loading");
    void api
      .listCommands(sessionId)
      .then((result) => {
        const source = result.commands ?? [];
        if (!source.length) return show("empty");
        show("ready", [...source.filter((command) => command.name.toLowerCase() !== "welcome"), ...onlyWelcome]);
      })
      .catch((error: unknown) => {
        const old = error instanceof ApiError && error.status === 404 && error.message === "Not Found";
        if (old) show("fallback", DEFAULT_SLASH_COMMANDS);
        else show("unavailable");
      });
    return () => {
      mounted = false;
    };
  }, [sessionId, retries]);

  const current = catalog.sessionId === sessionId;
  const missedReconnect = current && catalog.status === "unavailable" && catalog.connects !== connects;
  useEffect(() => {
    if (missedReconnect) setRetries((count) => count + 1);
  }, [missedReconnect]);

  return {
    status: current ? catalog.status : ("loading" as const),
    commands: current && (catalog.status === "ready" || catalog.status === "fallback") ? catalog.commands : onlyWelcome,
    retry: () => setRetries((count) => count + 1),
  };
}
