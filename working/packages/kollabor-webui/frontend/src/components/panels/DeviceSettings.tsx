import { useEffect, useMemo, useState } from "react";
import type { EngineApi, NetworkAgent, Session } from "@/api";
import { Button } from "@/components/ui/button";
import { messageOf } from "./useAgentDefinitionSaveQueue";

export function DeviceSettings({ api, onOpenAgent, onOpenApp }: {
  api: EngineApi;
  onOpenAgent?: (session: Session) => void;
  onOpenApp?: (session: Session | null) => void;
}) {
  const [devices, setDevices] = useState<NetworkAgent[]>([]);
  const [localName, setLocalName] = useState("");
  const [target, setTarget] = useState("");
  const [localAccess, setLocalAccess] = useState<boolean>();
  const [remote, setRemote] = useState<{ session: Session; access: boolean }>();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string>();
  const [targetError, setTargetError] = useState<string>();

  useEffect(() => {
    const abort = new AbortController();
    void api.listSessions(abort.signal).then(({ network }) => {
      if (abort.signal.aborted) return;
      setLocalName(network?.device ?? "");
      setDevices((network?.remote ?? []).map((agent) => network?.live === false ? { ...agent, state: "offline" } : agent));
    }).catch((reason) => { if (!abort.signal.aborted) setError(messageOf(reason)); });
    void api.localRemoteEdits().then(({ remote_edits }) => {
      if (!abort.signal.aborted) setLocalAccess(remote_edits);
    }).catch((reason) => { if (!abort.signal.aborted) setError(messageOf(reason)); });
    return () => abort.abort();
  }, [api]);

  const groups = useMemo(() => {
    const byDevice = new Map<string, Map<string, NetworkAgent>>();
    for (const agent of devices) {
      if (!agent.device || agent.device === localName || !agent.name) continue;
      const group = byDevice.get(agent.device) ?? new Map<string, NetworkAgent>();
      group.set(agent.handle ?? `${agent.name}@${agent.device}`, agent);
      byDevice.set(agent.device, group);
    }
    return byDevice;
  }, [devices, localName]);

  const selectedAgent = [...groups.values()].find((agents) => agents.has(target))?.get(target);

  useEffect(() => {
    let active = true;
    setRemote(undefined);
    setTargetError(undefined);
    if (target && selectedAgent?.state !== "offline") void (async () => {
      try {
        const session = await api.getSession(target);
        if (!active) return;
        const { remote_edits } = await api.remoteAgentSettingsAccess(session.session_id);
        if (active) setRemote({ session, access: remote_edits });
      } catch (reason) {
        if (active) setTargetError(messageOf(reason));
      }
    })();
    return () => { active = false; };
  }, [api, selectedAgent?.state, target]);

  async function toggleLocalAccess() {
    if (localAccess === undefined || saving) return;
    setSaving(true);
    setError(undefined);
    try {
      const { remote_edits } = await api.localRemoteEdits(!localAccess);
      setLocalAccess(remote_edits);
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-4">
      {error ? <p role="alert" className="text-destructive break-words text-sm">{error}</p> : null}
      <label className="grid gap-2 text-sm font-medium">
        Device and Agent
        <select value={target} onChange={(event) => setTarget(event.target.value)} className="bg-background border-input w-full rounded-md border p-2">
          <option value="">{localName || "This Device"}</option>
          {[...groups].map(([device, agents]) => (
            <optgroup key={device} label={device}>
              {[...agents].map(([handle, agent]) => (
                <option key={handle} value={handle}>{agent.name}{agent.workspace ? ` · ${agent.workspace}` : ""}</option>
              ))}
            </optgroup>
          ))}
        </select>
      </label>
      {target ? targetError ? <p role="alert" className="text-destructive break-words text-sm">{targetError}</p>
        : remote ? <div className="space-y-3 text-sm">
          <p className="font-medium">{remote.session.device}</p>
          {remote.session.workspace ? <p className="text-muted-foreground break-all">{remote.session.workspace}</p> : null}
          <p>{remote.access ? "Remote edits allowed" : "Read-only from this device"}</p>
          {onOpenApp ? <Button type="button" variant="outline" size="sm" onClick={() => onOpenApp(remote.session)}>Open App Settings</Button> : null}
          {onOpenAgent ? <Button type="button" variant="outline" size="sm" onClick={() => onOpenAgent(remote.session)}>Open Agent Settings</Button> : null}
        </div> : <p role="status" className="text-muted-foreground text-sm">
          {selectedAgent?.state === "offline" ? `${selectedAgent.device} is offline.` : "Loading device settings…"}
        </p>
        : <div className="flex flex-wrap items-start justify-between gap-3 text-sm">
          <div>
            <p className="font-medium">Allow Remote Edits</p>
            <p className="text-muted-foreground mt-1">Allow trusted devices on an Open network to edit agent settings here.</p>
          </div>
          {onOpenApp ? <Button type="button" variant="outline" size="sm" onClick={() => onOpenApp(null)}>Open Local App Settings</Button> : null}
          <Button type="button" variant="outline" role="switch" aria-label="Allow Remote Edits" aria-checked={localAccess === true}
            disabled={localAccess === undefined || saving} onClick={() => void toggleLocalAccess()}>
            {localAccess === undefined ? "Unavailable" : localAccess ? "On" : "Off"}
          </Button>
        </div>}
    </div>
  );
}
