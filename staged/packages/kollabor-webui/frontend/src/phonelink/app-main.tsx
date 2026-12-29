// The phone app. It is served by the user's own computer and runs only after
// the loader has checked the computer's signature on these exact bytes.
import { createRoot } from "react-dom/client";
import { TooltipProvider } from "@/components/ui/tooltip";
import { REDACTED_ROOT_ERROR_OPTIONS } from "@/plugins/plugin-errors";
import App from "@/App";
import { engineApi } from "@/api";
import { renewNotifications } from "@/phonelink/notifications";
import "@/styles.css";

document.documentElement.classList.add("dark");
createRoot(document.getElementById("root")!, REDACTED_ROOT_ERROR_OPTIONS).render(
  <TooltipProvider>
    {/* App keeps these two values at the space the keyboard leaves. */}
    <div className="h-[var(--visual-viewport-height,100dvh)] min-h-0 translate-y-[var(--visual-viewport-offset-top,0px)] overflow-hidden">
      <App contained />
    </div>
  </TooltipProvider>,
);
void renewNotifications(engineApi).catch(() => undefined); // the next start tries again
