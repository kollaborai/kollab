import type { Loadout } from "@/api";
import { titleCase } from "@/components/panels/panel-model";
import { providerProfileLabel } from "@/components/panels/provider-profile-label";

/** Shared Profile name and provider/model/effort detail used by launch selects. */
export function LoadoutOption({ loadout }: { loadout: Loadout }) {
  return (
    <span className="flex min-w-0 flex-col items-start leading-tight">
      <span className="max-w-full truncate">{loadout.name}</span>
      <span className="text-muted-foreground max-w-full truncate text-xs font-normal">
        {providerProfileLabel(loadout.provider_profile)} · {loadout.model} · {titleCase(loadout.effort || "Default")}
      </span>
    </span>
  );
}
