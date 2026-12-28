import { useEffect, useState } from "react";
import { Switch } from "@/components/ui/switch";
import {
  biometricLabel,
  readBiometricSettings,
  saveBiometricSettings,
  type BiometricLabel,
  type BiometricSettings,
} from "@/phonelink/biometric";

export function BiometricSettingsPanel() {
  const [settings, setSettings] = useState(() => readBiometricSettings(true));
  const [label, setLabel] = useState<BiometricLabel>("Face ID");

  useEffect(() => {
    let active = true;
    void biometricLabel().then((next) => {
      if (active) setLabel(next);
    });
    return () => { active = false; };
  }, []);

  const update = (key: keyof BiometricSettings, checked: boolean) => {
    const next = { ...settings, [key]: checked };
    setSettings(next);
    saveBiometricSettings(next);
  };

  return (
    <section aria-label="Security settings" className="min-h-0 flex-1 overflow-y-auto px-4 pt-2 pb-5 sm:px-6">
      <div className="mx-auto grid w-full max-w-2xl gap-1">
        <p className="text-muted-foreground px-1 pb-3 text-sm">
          Protect access to this phone and command approvals. Your device passcode is available as a fallback.
        </p>
        <div className="flex min-h-16 items-center justify-between gap-5 px-1 py-3">
          <div className="min-w-0">
            <p className="text-sm font-medium">Require {label}</p>
            <p id="biometric-app-lock-description" className="text-muted-foreground mt-1 text-xs leading-relaxed">
              Ask when Kollab returns after five minutes in the background.
            </p>
          </div>
          <Switch
            aria-label={`Require ${label}`}
            aria-describedby="biometric-app-lock-description"
            checked={settings.requireAppUnlock}
            onCheckedChange={(checked) => update("requireAppUnlock", checked)}
          />
        </div>
        <div className="flex min-h-16 items-center justify-between gap-5 px-1 py-3">
          <div className="min-w-0">
            <p className="text-sm font-medium">Require {label} to Approve Commands</p>
            <p id="biometric-approval-description" className="text-muted-foreground mt-1 text-xs leading-relaxed">
              Ask before every command approval.
            </p>
          </div>
          <Switch
            aria-label={`Require ${label} to Approve Commands`}
            aria-describedby="biometric-approval-description"
            checked={settings.requireCommandApproval}
            onCheckedChange={(checked) => update("requireCommandApproval", checked)}
          />
        </div>
      </div>
    </section>
  );
}
