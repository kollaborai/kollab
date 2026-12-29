import { useState, type ReactNode } from "react";
import type { EngineApi } from "@/api";
import { Button } from "@/components/ui/button";

/** Installs a missing built-in ACP adapter. Add Provider and Providers both show it (#2667). */
export function AdapterInstall({ api, adapter, disabled, onInstalled, children }: {
  api: EngineApi;
  adapter: string;
  disabled?: boolean;
  onInstalled: () => Promise<unknown> | void;
  children?: ReactNode;
}) {
  const [installing, setInstalling] = useState(false);
  const [failure, setFailure] = useState<{ error: string; message: string } | null>(null);
  const install = async () => {
    setInstalling(true);
    setFailure(null);
    try {
      const result = await api.installAcpAdapter(adapter);
      if (result.success) { setInstalling(false); await onInstalled(); return; }
      setFailure({ error: result.error ?? "", message: result.message || "The install failed." });
    } catch (reason) {
      setFailure({ error: "", message: reason instanceof Error ? reason.message : String(reason) });
    }
    setInstalling(false);
  };
  return (
    <div aria-label="Install Adapter" className="space-y-2 rounded-lg bg-muted/50 p-3">
      <p className="text-sm">Kollab needs to install the {adapter === "codex-cli" ? "Codex" : adapter === "opencode" ? "OpenCode" : "Claude Code"} adapter.</p>
      <Button type="button" variant="secondary" className="pointer-coarse:min-h-11" disabled={installing || disabled} onClick={() => void install()}>{installing ? "Installing…" : "Install"}</Button>
      {failure?.error === "node_missing" ? <p role="alert" className="text-sm text-destructive">Node.js is needed to install this adapter. Get it from <a className="underline" href="https://nodejs.org" target="_blank" rel="noreferrer">nodejs.org</a>, then try again.</p> : failure ? <p role="alert" className="text-sm text-destructive">{failure.message}</p> : null}
      {children}
    </div>
  );
}
