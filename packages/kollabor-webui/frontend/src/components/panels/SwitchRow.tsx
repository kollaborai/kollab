import { useId, type ComponentProps } from "react";
import { Switch } from "@/components/ui/switch";

/** One setting: its name, what it does, and the switch. */
export function SwitchRow({ label, help, ...props }: { label: string; help?: string } & ComponentProps<typeof Switch>) {
  const helpId = useId();
  return (
    <div className="flex min-h-16 items-center justify-between gap-5 px-1 py-3">
      <div className="min-w-0">
        <p className="text-sm font-medium">{label}</p>
        {help ? <p id={helpId} className="text-muted-foreground mt-1 text-xs leading-relaxed">{help}</p> : null}
      </div>
      <Switch aria-label={label} aria-describedby={help ? helpId : undefined} {...props} />
    </div>
  );
}
