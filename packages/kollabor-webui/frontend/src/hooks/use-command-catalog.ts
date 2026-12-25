import { useEffect, useState } from "react";

import { ApiError, DEFAULT_SLASH_COMMANDS, type EngineApi, type SlashCommand } from "@/api";

const welcomeCommand = DEFAULT_SLASH_COMMANDS.find((command) => command.name === "welcome");
const onlyWelcome = welcomeCommand ? [welcomeCommand] : [];

type CommandCatalog = {
  sessionId: string;
  status: "loading" | "ready" | "empty" | "unavailable" | "fallback";
  commands: SlashCommand[];
};

/** The slash commands of one chat, and how loading them went. */
export function useCommandCatalog(api: Pick<EngineApi, "listCommands">, sessionId: string) {
  const [catalog, setCatalog] = useState<CommandCatalog>({ sessionId: "", status: "loading", commands: [] });
  const [retries, setRetries] = useState(0);

  useEffect(() => {
    let mounted = true;
    const show = (status: CommandCatalog["status"], commands: SlashCommand[] = []) => {
      if (mounted) setCatalog({ sessionId, status, commands });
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
  return {
    status: current ? catalog.status : ("loading" as const),
    commands: current && (catalog.status === "ready" || catalog.status === "fallback") ? catalog.commands : onlyWelcome,
    retry: () => setRetries((count) => count + 1),
  };
}
