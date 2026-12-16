import { useCallback, useEffect, useState } from "react";
import { TickCircleFilled, RefreshFilled } from "@aliimam/icons";
import type { EngineApi, Profile, Session, SessionState } from "@/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { PathText } from "@/components/ui/path-text";
import { segmentedItem, segmentedTrack } from "@/components/ui/segmented";
import { cn } from "@/lib/utils";
import { agentName, sessionHeading } from "@/utils/session-display";
import { roleNameFromBundles, titleCase } from "./panel-model";
import { useRoleBundles } from "@/hooks/use-role-bundles";
import { VersionsSection } from "./VersionsSection";
import { providerProfileLabel } from "@/components/panels/provider-profile-label";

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
  const [editProfile, setEditProfile] = useState(
    session.profile || profiles[0]?.name || "default",
  );
  const [editModel, setEditModel] = useState(session.model || "");
  const [editEffort, setEditEffort] = useState(session.effort || "");
  const [profileSearch, setProfileSearch] = useState("");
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
  const selectedACP = profiles.find((profile) => profile.name === editProfile)?.provider === "acp"
    || (editProfile === session.profile && session.provider === "acp");

  const loadSettings = useCallback(async () => {
    setSettingsBusy(true);
    try {
      setSettings(await api.getSessionState(session.session_id));
    } catch (error) {
      setMessage({
        ok: false,
        text: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setSettingsBusy(false);
    }
  }, [api, session.session_id]);

  useEffect(() => {
    void loadSettings();
  }, [loadSettings]);

  // The Model and Loadouts tabs change the session underneath this form. Follow
  // it, or Apply would put the stale model back as an override.
  useEffect(() => {
    setEditProfile(session.profile || profiles[0]?.name || "default");
    setEditModel(session.model || "");
    setEditEffort(session.effort || "");
  }, [session.profile, session.model, session.effort]); // profiles only seeds the fallback name

  const apply = async () => {
    setApplyBusy(true);
    try {
      const updated = await api.setSessionProfile(
        session.session_id,
        editProfile,
        selectedACP ? undefined : editModel.trim() || undefined,
        editEffort.trim() || undefined,
      );
      onSessionUpdated(updated);
      setEditModel(updated.model || "");
      setEditEffort(updated.effort || "");
      setMessage({
        ok: true,
        text: `Session settings applied: ${updated.model || editProfile}`,
      });
      await loadSettings();
    } catch (error) {
      setMessage({
        ok: false,
        text: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setApplyBusy(false);
    }
  };

  const reset = () => {
    setEditProfile(session.profile || profiles[0]?.name || "default");
    setEditModel(session.model || "");
    setEditEffort(session.effort || "");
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
          <label
            className="text-muted-foreground text-xs font-medium"
            htmlFor="settings-profile"
          >
            Profile
          </label>
          {profiles.length <= 12 ? (
            <div className={segmentedTrack} role="group" aria-label="Session profile">
              {(profiles.length ? profiles : [{ name: editProfile, model: "" } as Profile]).map((profile) => <Button key={profile.name} type="button" size="sm" variant="ghost" disabled={applyBusy} aria-pressed={editProfile === profile.name} onClick={() => setEditProfile(profile.name)} className={segmentedItem(editProfile === profile.name, "max-w-full whitespace-normal")}>{providerProfileLabel(profile.name)}{profile.model ? ` · ${profile.model}` : ""}</Button>)}
            </div>
          ) : (
            <div className="grid gap-2">
              <Input aria-label="Search profiles" value={profileSearch} onChange={(event) => setProfileSearch(event.target.value)} placeholder="Search profiles…" disabled={applyBusy} />
              <div role="listbox" aria-label="Session profile" className="grid max-h-48 gap-px overflow-y-auto rounded-xl bg-foreground/[0.035] p-1">
                {profiles.filter((profile) => `${providerProfileLabel(profile.name)} ${profile.model || ""}`.toLowerCase().includes(profileSearch.toLowerCase())).map((profile) => <Button key={profile.name} type="button" role="option" aria-selected={editProfile === profile.name} variant="ghost" size="sm" disabled={applyBusy} onClick={() => setEditProfile(profile.name)} className={cn("justify-start whitespace-normal text-left", editProfile === profile.name && "bg-background shadow-sm")}>{providerProfileLabel(profile.name)}{profile.model ? ` · ${profile.model}` : ""}</Button>)}
              </div>
            </div>
          )}
          {selectedACP ? (
            <p className="text-muted-foreground text-xs">
              Model and effort are managed in this harness. Choose another profile to use Kollab model overrides.
            </p>
          ) : null}
          <label
            className="text-muted-foreground text-xs font-medium"
            htmlFor="settings-model"
          >
            Model Override (Optional)
          </label>
          <Input
            id="settings-model"
            value={editModel}
            onChange={(event) => setEditModel(event.target.value)}
            placeholder={session.model || "Profile Default"}
            disabled={applyBusy || selectedACP}
            className="font-mono text-xs"
          />
          <label
            className="text-muted-foreground text-xs font-medium"
            htmlFor="settings-effort"
          >
            Effort Override (Optional)
          </label>
          <Input
            id="settings-effort"
            value={editEffort}
            onChange={(event) => setEditEffort(event.target.value)}
            placeholder={session.effort || "Profile Default"}
            disabled={applyBusy}
            className="text-[13px]"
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
                <TickCircleFilled className="size-3.5 text-emerald-500" />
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
                ? "text-xs text-emerald-700 break-words dark:text-emerald-300"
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
          <Button
            type="button"
            variant="ghost"
            onClick={reset}
            disabled={applyBusy}
          >
            Reset
          </Button>
          <Button
            type="button"
            onClick={() => void apply()}
            disabled={applyBusy || readOnly}
          >
            {applyBusy ? "Applying…" : "Apply"}
          </Button>
        </div>
      </footer>
    </div>
  );
}
