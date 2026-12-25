import { useEffect, useState } from "react";
import type { EngineApi, McpServer } from "@/api";
import { MetaballLoader } from "@/components/ui/metaball-loader";

type McpState =
  | { sessionId: string; status: "sessionless" | "loading" | "empty" | "error" }
  | { sessionId: string; status: "ready"; servers: Record<string, McpServer> };

const NOTE = "Per-agent choice is not built yet.";
const START = "Start a chat to see its MCP servers.";
const EMPTY = "No MCP servers are listed for this chat.";
const UNAVAILABLE = "MCP server status is unavailable.";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function readServers(reply: unknown): Record<string, McpServer> | null {
  if (!isRecord(reply) || !isRecord(reply.servers)) return null;
  for (const server of Object.values(reply.servers)) {
    if (!isRecord(server) || (server.status !== "connected" && server.status !== "disconnected")) return null;
    if (server.status === "connected" && !Number.isInteger(server.tool_count)) return null;
  }
  return reply.servers as Record<string, McpServer>;
}

export function AgentMcpServers({ api, sessionId }: { api: EngineApi; sessionId: string }) {
  const [state, setState] = useState<McpState>(() => ({
    sessionId,
    status: sessionId ? "loading" : "sessionless",
  }));

  useEffect(() => {
    let current = true;
    if (!sessionId) {
      setState({ sessionId, status: "sessionless" });
      return () => { current = false; };
    }

    setState({ sessionId, status: "loading" });
    void api.getSessionMcp(sessionId).then((reply) => {
      if (!current) return;
      const servers = readServers(reply);
      setState(servers === null
        ? { sessionId, status: "error" }
        : Object.keys(servers).length
          ? { sessionId, status: "ready", servers }
          : { sessionId, status: "empty" });
    }).catch(() => {
      if (current) setState({ sessionId, status: "error" });
    });
    return () => { current = false; };
  }, [api, sessionId]);

  const status = state.sessionId === sessionId
    ? state.status
    : sessionId ? "loading" : "sessionless";
  const servers = state.sessionId === sessionId && state.status === "ready" ? state.servers : null;

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3 px-4 py-4 text-sm sm:px-6">
      <p className="text-muted-foreground">{NOTE}</p>
      {status === "sessionless" ? <p className="text-muted-foreground">{START}</p>
        : status === "loading" ? <div className="flex flex-1 items-center justify-center"><MetaballLoader size={16} label="Loading MCP servers" /></div>
          : status === "empty" ? <p className="text-muted-foreground">{EMPTY}</p>
            : status === "error" ? <p role="alert" className="text-destructive">{UNAVAILABLE}</p>
              : servers ? (
                <div className="min-h-0 overflow-y-auto rounded-lg bg-foreground/[0.035]">
                  {Object.entries(servers).map(([name, server]) => (
                    <div key={name} className="flex items-center justify-between gap-4 px-3 py-2.5">
                      <span className="min-w-0 break-words">{name}</span>
                      <span className="text-muted-foreground shrink-0">
                        {server.status === "connected"
                          ? `Connected · ${server.tool_count} ${server.tool_count === 1 ? "Tool" : "Tools"}`
                          : "Not Connected"}
                      </span>
                    </div>
                  ))}
                </div>
              ) : null}
    </div>
  );
}

export function AgentPlugins() {
  return <div className="flex flex-1 px-4 py-5 text-sm text-muted-foreground sm:px-6">{NOTE}</div>;
}
