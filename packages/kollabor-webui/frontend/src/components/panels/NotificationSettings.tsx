import { useCallback, useEffect, useState } from "react";
import { errorText, type PhoneNotifications } from "@/api";
import { SwitchRow } from "@/components/panels/SwitchRow";
import { Button } from "@/components/ui/button";
import type { NativeNotifications, NotificationsApi } from "@/phonelink/notifications";

const DETAILS = [
  { key: "finished", label: "When an Agent Finishes" },
  { key: "approval", label: "When an Agent Needs Approval" },
  {
    key: "show_text",
    label: "Show What It Says",
    help: "Off: only the agent's name and that it finished or needs approval.",
  },
] as const;

/** A computer from before #3534 refuses the request with this sentence. */
const OLD_COMPUTER = "This action is available only on the computer.";

/** What agents tell this phone while Kollab is closed. The computer keeps the switches and does the telling. */
export function NotificationSettingsPanel({ api, native }: { api: NotificationsApi; native: NativeNotifications }) {
  const [saved, setSaved] = useState<PhoneNotifications | null>(null);
  const [saving, setSaving] = useState<PhoneNotifications | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      setSaved(await api.phoneNotifications());
    } catch (reason) {
      const text = errorText(reason);
      setError(text === OLD_COMPUTER ? "Open Kollab on your computer and press Update Now, then try again." : text);
    }
  }, [api]);
  useEffect(() => void load(), [load]);

  /** Save the switches. The answer says what went wrong, or nothing. */
  const save = async (next: PhoneNotifications): Promise<string> => {
    let address: Awaited<ReturnType<NativeNotifications["enable"]>> = null;
    if (next.on) {
      try {
        address = await native.enable();
      } catch {
        return "Your phone could not start notifications. Try again.";
      }
      if (!address) return `Notifications are off for Kollab in the ${native.platform === "ios" ? "iPhone's" : "phone's"} settings.`;
    }
    const { finished, approval, show_text } = next;
    try {
      await api.savePhoneNotifications(
        address && { platform: native.platform, ...address, finished, approval, show_text },
      );
    } catch {
      return "Your computer could not save this. Try again.";
    }
    setSaved(next);
    return "";
  };

  const row = (key: "on" | (typeof DETAILS)[number]["key"], label: string, help?: string) => {
    const now = (saving ?? saved)!;
    return (
      <SwitchRow
        key={key}
        label={label}
        help={help}
        checked={now[key]}
        disabled={saving !== null}
        onCheckedChange={(checked) => {
          const next = { ...now, [key]: checked };
          setSaving(next);
          setError("");
          void save(next).then((problem) => {
            setError(problem);
            setSaving(null);
          });
        }}
      />
    );
  };

  return (
    <section aria-label="Notification settings" className="min-h-0 flex-1 overflow-y-auto px-4 pt-2 pb-5 sm:px-6">
      <div className="mx-auto grid w-full max-w-2xl gap-1">
        {!saved ? (
          error ? null : <p role="status" className="text-muted-foreground px-1 text-sm">Loading notification settings…</p>
        ) : !saved.platforms.includes(native.platform) ? (
          <p className="text-muted-foreground px-1 text-sm">Notifications need the relay of kollabor.ai.</p>
        ) : (
          <>
            {row("on", "Notifications", "Agents reach you while Kollab is closed.")}
            {saved.on ? DETAILS.map(({ key, label, ...rest }) => row(key, label, "help" in rest ? rest.help : undefined)) : null}
          </>
        )}
        {error ? <p role="alert" className="text-destructive px-1 text-sm break-words">{error}</p> : null}
        {error.startsWith("Notifications are off for Kollab") && native.openSettings ? (
          <Button size="sm" variant="outline" className="mt-2 justify-self-start" onClick={() => void native.openSettings?.()}>Open Settings</Button>
        ) : null}
        {error && !saved ? (
          <Button size="sm" variant="outline" className="mt-2 justify-self-start" onClick={() => void load()}>Try Again</Button>
        ) : null}
      </div>
    </section>
  );
}
