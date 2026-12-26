import { createContext, useContext, type FC } from "react";
import type { PanelOpenRequest } from "@/components/panels/panel-model";
import { Button } from "@/components/ui/button";
import { CHAT_NEEDS_PROVIDER } from "@/provider-readiness";

/** Opens a Settings tab from inside a message; undefined where the thread has no Settings to open. */
export const OpenPanelContext = createContext<((request: PanelOpenRequest) => void) | undefined>(undefined);

/** A message that failed because no provider is set up: what to do, and the button that goes there (#3353). */
export const ProviderUnavailableNotice: FC = () => {
  const openPanel = useContext(OpenPanelContext);
  return (
    <div data-slot="kollab_provider-unavailable" role="alert" className="flex flex-col items-start gap-2">
      <p>{CHAT_NEEDS_PROVIDER}</p>
      {openPanel ? (
        <Button
          type="button"
          size="sm"
          variant="secondary"
          className="pointer-coarse:min-h-11"
          onClick={() => openPanel({ tab: "providers" })}
        >
          Open Providers
        </Button>
      ) : null}
    </div>
  );
};
