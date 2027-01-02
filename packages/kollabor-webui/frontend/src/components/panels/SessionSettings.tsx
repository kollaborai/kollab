import { useCallback, useEffect, useRef, useState } from "react";
import { TickCircleFilled, RefreshFilled } from "@aliimam/icons";
import type { EngineApi, ModelChoice, Profile, Session, SessionState } from "@/api";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { PathText } from "@/components/ui/path-text";
import { agentName, sessionHeading } from "@/utils/session-display";
import { roleNameFromBundles, titleCase } from "./panel-model";
import { useRoleBundles } from "@/hooks/use-role-bundles";
import { VersionsSection } from "./VersionsSection";
import { ModelPicker } from "@/components/shell/ModelPicker";
import { applyModelChoice, PickError } from "@/components/shell/model-choice";

function daemonLifetime(start: number, now: number): string {
  const minutes = Math.max(0, Math.floor((now - start) / 60000));
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor((minutes % 1440) / 60);
  const parts = [days ? `${days} d` : "", hours ? `${hours} h` : "", `${minutes % 60} min`].filter(Boolean);
  const date = new Intl.DateTimeFormat(undefined, {
    dateStyle: "long", timeStyle: "short",
  }).format(start);
  const zone = new Intl.DateTimeFormat(undefined, { timeZoneName: "short" })
    .formatToParts(start).find((part) => part.type === "timeZoneName")?.value || "";
  return `Running since ${date} ${zone} (${parts.join(" ")})`;
}

/**
 * The Session tab: profile / model / effort overrides for this daemon only.
 * Nothing here is written to a profile or to config.
 */
export function SessionSettings({
  api,
  session,
  displayName,
  profiles,
  onSessionUpdated,
  hub,
  readOnly = false,
}: {
  api: EngineApi;
  readOnly?: boolean;
  session: Session;
  /** The agent's persona name ("Maya Lindqvist"), when it has one. */
  displayName?: string;
  profiles: Profile[];
  onSessionUpdated: (session: Session) => void;
  hub?: { on: boolean | null; set: (enabled: boolean) => Promise<void> };
}) {
  const bundles = useRoleBundles(api, session.workspace || "", !session.device);
  const [settings, setSettings] = useState<SessionState | null>(null);
  const [settingsBusy, setSettingsBusy] = useState(false);
  const [daemonStart, setDaemonStart] = useState<number | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const request = useRef(0);
  const [applyBusy, setApplyBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(
    null,
  );
  const [hubOn, setHubOn] = useState(hub?.on ?? false);
  const [hubBusy, setHubBusy] = useState(false);
  useEffect(() => setHubOn(hub?.on ?? false), [hub?.on]);
  const switchHub = async (enabled: boolean) => {
    if (!hub || hub.on === null || hubBusy) return;
    setHubOn(enabled);
    setHubBusy(true);
    try {
      await hub.set(enabled);
    } catch (error) {
      setHubOn(!enabled);
      setMessage({ ok: false, text: error instanceof Error ? error.message : String(error) });
    } finally {
      setHubBusy(false);
    }
  };

  const sessionLabel = sessionHeading(session, displayName);
  const workspace = String(
    settings?.system?.cwd || session.workspace || "current project",
  );
  const loadSettings = useCallback(async () => {
    const current = ++request.current;
    setSettingsBusy(true);
    try {
      const state = await api.getSessionState(session.session_id);
      if (current !== request.current) return;
      const received = Date.now();
      const uptime = state.system?.daemon_uptime_seconds;
      setNow(received);
      setDaemonStart(typeof uptime === "number" && Number.isFinite(uptime) && uptime > 0
        && Number.isFinite(received - uptime * 1000) && Math.abs(received - uptime * 1000) <= 8640000000000000
        ? received - uptime * 1000 : null);
      setSettings(state);
    } catch (error) {
      if (current !== request.current) return;
      setSettings(null);
      setDaemonStart(null);
      setMessage({
        ok: false,
        text: error instanceof Error ? error.message : String(error),
      });
    } finally {
      if (current === request.current) setSettingsBusy(false);
    }
  }, [api, session.session_id]);

  useEffect(() => {
    void loadSettings();
    return () => {
      request.current += 1; // an answer that is still on its way belongs to the session before
      setSettings(null);
      setDaemonStart(null);
    };
  }, [loadSettings]);

  useEffect(() => {
    if (daemonStart === null) return;
    const timer = window.setInterval(() => setNow(Date.now()), 60000);
    return () => window.clearInterval(timer);
  }, [daemonStart]);

  const apply = async (choice: ModelChoice) => {
    setApplyBusy(true);
    setMessage(null);
    try {
      const updated = await applyModelChoice(api, session, choice);
      onSessionUpdated(updated);
      setMessage({ ok: true, text: `Session settings applied: ${updated.model || choice.profile}` });
      await loadSettings();
    } catch (error) {
      if (error instanceof PickError && error.session) onSessionUpdated(error.session);
      setMessage({ ok: false, text: error instanceof Error ? error.message : String(error) });
    } finally {
      setApplyBusy(false);
    }
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="grid min-h-0 flex-1 content-start gap-4 overflow-y-auto px-4 pt-2 pb-4 text-sm sm:px-6">
        <p className="text-muted-foreground text-sm">
          Live settings for this session. They apply now and
          do not rewrite your saved profile.
        </p>
        <div className="grid grid-cols-[6rem_minmax(0,1fr)] items-center gap-x-3 gap-y-1.5 rounded-xl bg-foreground/[0.035] px-3.5 py-3 sm:grid-cols-[7rem_minmax(0,1fr)]">
          <span className="text-muted-foreground">Session</span>
          <span className="break-all">{sessionLabel}</span>
          <span className="text-muted-foreground">Agent</span>
          <span className="break-words">
            {session.identity ? agentName(session.identity, displayName) : "Unassigned"}
          </span>
          <span className="text-muted-foreground">Type</span>
          <span className="break-words">{roleNameFromBundles(session.agent, bundles)}</span>
          <span className="text-muted-foreground">Workspace</span>
          <PathText path={workspace} />
        </div>
        {hub ? (
          <div className="flex items-start justify-between gap-3 rounded-xl bg-foreground/[0.035] px-3.5 py-3">
            <div className="flex min-w-0 flex-col gap-0.5">
              <label htmlFor="settings-hub" className="font-medium">Hub</label>
              <p className="text-muted-foreground text-xs">
                {hub.on === null
                  ? "This session has no running agent, so there is nothing to switch."
                  : hubOn
                    ? "On the hub: it can see and message your other agents."
                    : "Off the hub: your other agents can't see it or message it. Your chat with it keeps working."}
              </p>
            </div>
            <Switch
              id="settings-hub"
              checked={hubOn}
              onCheckedChange={(next) => void switchHub(next)}
              disabled={hub.on === null || hubBusy}
            />
          </div>
        ) : null}
        <div className="grid gap-2">
          <span className="text-muted-foreground text-xs font-medium">Model</span>
          <ModelPicker
            api={api}
            profiles={session.device ? [] : profiles}
            value={{ profile: session.profile || profiles[0]?.name || "default", model: session.model || "", effort: session.effort || "" }}
            onPick={(choice) => void apply(choice)}
            disabled={readOnly || applyBusy || (!session.device && !profiles.length)}
            folder={session.workspace || ""}
            session={session.device ? session.session_id : ""}
          />
        </div>
        <div className="rounded-xl bg-foreground/[0.035] px-3.5 py-3 text-xs">
          {settingsBusy ? (
            <span className="text-muted-foreground">
              Refreshing…
            </span>
          ) : settings ? (
            <div className="grid gap-1.5">
              <div className="flex items-center gap-2 font-medium">
                <TickCircleFilled className="size-3.5 text-highlight" />
                Connected
              </div>
              <span className="text-muted-foreground break-words">
                Process ID{" "}
                {String(
                  settings.system?.daemon_pid || session.daemon_pid || "—",
                )}{" "}
                · {String(settings.system?.git_branch || "No Git Branch")}
              </span>
              <span className="text-muted-foreground break-words">
                Background process: {daemonStart === null ? "Start time not available" : daemonLifetime(daemonStart, now)}
              </span>
              <span className="text-muted-foreground break-words">
                Hub{" "}
                {titleCase(
                  String(settings.hub?.my_identity || session.identity || "unassigned"),
                )}{" "}
                ·{" "}
                {settings.processing?.is_processing ? "Working" : "Idle"}
              </span>
              {settings.agent?.description ? (
                <span className="text-muted-foreground break-words">
                  {String(settings.agent.description)}
                </span>
              ) : null}
            </div>
          ) : (
            <span className="text-muted-foreground">
              No live state available.
            </span>
          )}
        </div>
        <VersionsSection api={api} />
      </div>
      <footer className="bg-foreground/[0.025] flex shrink-0 flex-col gap-2 px-4 py-3 sm:px-6">
        {message ? (
          <p
            role="status"
            className={
              message.ok
                ? "text-xs text-highlight break-words"
                : "text-destructive text-xs break-words"
            }
          >
            {message.text}
          </p>
        ) : null}
        <div className="flex items-center gap-2">
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label="Refresh"
            title="Refresh"
            className="text-muted-foreground hover:text-foreground mr-auto -ml-2"
            onClick={() => void loadSettings()}
          >
            <RefreshFilled className="size-4" />
          </Button>
        </div>
      </footer>
    </div>
  );
}
