import type { FC, ReactNode } from "react";
import { AddFilled } from "@aliimam/icons";
import { Button } from "@/components/ui/button";
import { MetaballLoader } from "@/components/ui/metaball-loader";
import { HOME_NEEDS_PROVIDER } from "@/provider-readiness";

/**
 * Home's status line and its buttons. While the model a new session would start on has no working provider, the line
 * says so and Add Provider takes the place of Start Session (#3353).
 */
export const HomeStart: FC<{
  error: string | null;
  busy: boolean;
  busyMessage: string;
  modelLabel: string;
  /** Undefined while the engine has not answered for the chosen folder: home then claims nothing. */
  providerReady: boolean | undefined;
  onStart: () => void;
  onAddProvider: () => void;
  /** The buttons after the first one. */
  children?: ReactNode;
}> = ({ error, busy, busyMessage, modelLabel, providerReady, onStart, onAddProvider, children }) => {
  const needsProvider = !busy && providerReady === false;
  const status = providerReady ? `Ready on ${modelLabel}. Start a session to begin.` : "\u00a0";
  return (
    <>
      <p className={error ? "text-destructive max-w-md text-sm" : "text-muted-foreground max-w-md text-sm"}>
        {error ||
          (busy ? busyMessage : needsProvider ? HOME_NEEDS_PROVIDER : status)}
      </p>
      <div className="flex flex-wrap items-center justify-center gap-2">
        {needsProvider ? (
          <Button type="button" onClick={onAddProvider}>
            <AddFilled className="size-4" />
            Add Provider
          </Button>
        ) : (
          <Button type="button" onClick={onStart} disabled={busy}>
            {busy ? <MetaballLoader size={16} aria-hidden="true" /> : <AddFilled className="size-4" />}
            {busy ? "Starting…" : "Start Session"}
          </Button>
        )}
        {children}
      </div>
    </>
  );
};
