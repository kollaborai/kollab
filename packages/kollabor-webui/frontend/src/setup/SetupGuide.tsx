import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { TickCircleFilled, CloseCircleFilled } from "@aliimam/icons";
import type { EngineApi } from "@/api";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import {
  SETUP_STEPS,
  STORAGE_KEY,
  emptyFacts,
  getStartedOpensSetup,
  hasChosenProvider,
  loadGuideState,
  nextStep,
  resolveStep,
  saveGuideState,
  shouldPersistGuide,
  stepIndex,
  stepTarget,
  type GuideState,
  type SetupFacts,
} from "./guide-model";

/** Live engine facts for gating, plus the callbacks each step drives. */
export type SetupGuideProps = {
  api: EngineApi;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onDismiss?: () => void;
  /** Open the Settings dialog on a tab (setup adds a profile, network joins). */
  onOpenSettings: (tab: "setup" | "network") => void;
  /** Start a new session (the first-agent step). */
  onStartSession: () => void;
};

/**
 * First-run walkthrough: step-by-step, skippable, resumable. Progress lives in
 * localStorage under STORAGE_KEY; every gate reads real engine data, and each
 * step's action opens the same surfaces the menus use — no fake endpoints.
 */
export function SetupGuide({
  api,
  open,
  onOpenChange,
  onDismiss,
  onOpenSettings,
  onStartSession,
}: SetupGuideProps) {
  const [state, setState] = useState<GuideState>(() => {
    if (typeof window === "undefined") return loadGuideState(null);
    return loadGuideState(window.localStorage.getItem(STORAGE_KEY));
  });
  const [facts, setFacts] = useState<SetupFacts>(emptyFacts);
  const [factsLoaded, setFactsLoaded] = useState(false);
  const pendingProviderHandoffRef = useRef(false);

  // Persist every transition; a reload resumes where the user left off.
  // The persist decision itself is pure (guide-model shouldPersistGuide):
  // the untouched first-run state must not reach storage, or App's first-run
  // check is dead again (#1098).
  const prevStateRef = useRef(state);
  useEffect(() => {
    const prev = prevStateRef.current;
    prevStateRef.current = state;
    if (typeof window === "undefined") return;
    if (!shouldPersistGuide(prev, state)) return;
    window.localStorage.setItem(STORAGE_KEY, saveGuideState(state));
  }, [state]);

  // Re-read engine facts while shown so completed steps disappear live.
  useEffect(() => {
    if (!open) {
      setFactsLoaded(false);
      pendingProviderHandoffRef.current = false;
      return;
    }
    let mounted = true;
    setFactsLoaded(false);
    (async () => {
      const profilesRequest = api.listProfiles().then(
        (profiles) => ({ profiles, loaded: true }),
        () => ({
          profiles: { profiles: [], active: undefined },
          loaded: false,
        }),
      );
      void profilesRequest.then(({ profiles, loaded }) => {
        if (!mounted) return;
        if (!loaded) pendingProviderHandoffRef.current = false;
        setFacts((prev) => ({
          ...prev,
          providerChosen: hasChosenProvider(profiles.profiles || [], profiles.active),
          activeProfile: profiles.active ?? null,
        }));
        setFactsLoaded(loaded);
      });
      const [profileResult, sessions, agents] = await Promise.all([
        profilesRequest,
        api
          .listSessions()
          .catch(() => null)
          .then((result) => result ?? null),
        api.listAgentPool().catch(() => ({ agents: [] })),
      ]);
      if (!mounted) return;
      const { profiles } = profileResult;
      setFacts({
        providerChosen: hasChosenProvider(profiles.profiles || [], profiles.active),
        activeProfile: profiles.active ?? null,
        anyAgentActive: (agents.agents || []).some((agent) => agent.active),
        networkLive: Boolean(
          sessions?.network?.live ||
            (sessions?.network?.remote || []).some(
              (agent) => agent.state !== "offline",
            ) ||
            (sessions?.network?.networks || []).some((group) => group.live),
        ),
      });
    })();
    return () => {
      mounted = false;
    };
  }, [api, open]);

  // A click made before /profiles settles stays actionable. Defer the provider
  // handoff until the active profile is known so existing setups are not opened
  // into Settings > Setup just because the response is slow.
  useEffect(() => {
    if (!open || !factsLoaded || !pendingProviderHandoffRef.current) return;
    pendingProviderHandoffRef.current = false;
    if (getStartedOpensSetup(facts)) onOpenSettings("setup");
  }, [facts, factsLoaded, onOpenSettings, open]);

  const { step, skipped } = useMemo(
    () => resolveStep(state, facts),
    [state, facts],
  );
  const current = SETUP_STEPS[stepIndex(step)];
  const target = stepTarget(step);

  const advance = useCallback(() => {
    setState((prev) => ({ ...prev, step: nextStep(resolveStep(prev, facts).step) }));
  }, [facts]);

  // Welcome's "Get Started": Settings > Setup is the one provider screen, so open it
  // there until a provider is chosen, then carry on to what is left (#1217).
  const getStarted = useCallback(() => {
    if (!factsLoaded) pendingProviderHandoffRef.current = true;
    else if (getStartedOpensSetup(facts)) onOpenSettings("setup");
    advance();
  }, [factsLoaded, facts, onOpenSettings, advance]);

  const dismiss = useCallback(() => {
    setState((prev) => ({ ...prev, dismissed: true }));
    onDismiss?.();
    onOpenChange(false);
  }, [onDismiss, onOpenChange]);

  const runTarget = useCallback(() => {
    if (!target) return;
    if (target === "settings:network") onOpenSettings("network");
    else onStartSession();
    // Opening the surface counts as engaging the step; move on so a reopen
    // resumes at what is left.
    advance();
  }, [target, onOpenSettings, onStartSession, advance]);

  if (open && state.dismissed) {
    // A dismissed guide asked to reopen (menu entry): resume, do not reset.
    setState((prev) => ({ ...prev, dismissed: false }));
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) dismiss();
      }}
    >
      {/* The guide draws its own header skip button; suppress the
          DialogContent default close so the dialog shows one X, not two. */}
      <DialogContent
        showCloseButton={false}
        className="data-[state=open]:[--tw-enter-opacity:1] flex max-h-[min(80dvh,calc(100dvh-2*var(--safe-top)))] w-full flex-col gap-0 overflow-hidden p-0 sm:max-w-xl"
      >
        <div className="flex shrink-0 items-start justify-between gap-2 px-6 pt-5">
          <div className="min-w-0">
            <DialogTitle className="text-lg leading-none font-semibold">
              {current.title}
            </DialogTitle>
            <DialogDescription className="mt-1.5 break-words">
              {current.blurb}
            </DialogDescription>
          </div>
          <Button
            type="button"
            size="xs"
            variant="ghost"
            aria-label="Skip setup"
            onClick={dismiss}
          >
            <CloseCircleFilled />
          </Button>
        </div>
        <div className="min-h-0 overflow-y-auto px-6 py-4">
          <ol className="flex flex-col gap-1.5" aria-label="Setup steps">
            {SETUP_STEPS.filter((item) => item.id !== "done").map((item) => {
              const position = stepIndex(item.id);
              const here = position === stepIndex(step);
              const complete =
                position < stepIndex(step) || skipped.includes(item.id);
              return (
                <li
                  key={item.id}
                  aria-current={here ? "step" : undefined}
                  className={cn(
                    "flex items-center gap-2 rounded-md px-2 py-1.5 text-sm",
                    here && "bg-muted font-medium",
                    complete && !here && "text-muted-foreground",
                  )}
                  data-testid={`setup-step-${item.id}`}
                >
                {complete ? (
                  <TickCircleFilled className="size-4 shrink-0 text-highlight" />
                ) : (
                  <span
                    aria-hidden="true"
                    className={cn(
                      "size-2 shrink-0 rounded-full",
                      here ? "bg-primary" : "bg-muted-foreground/40",
                    )}
                  />
                )}
                <span className="min-w-0 flex-1 truncate">{item.title}</span>
              </li>
            );
          })}
          </ol>
        </div>
        <footer className="flex shrink-0 flex-wrap items-center justify-between gap-2 px-6 pt-3 pb-3">
          {target ? (
            <Button type="button" variant="ghost" onClick={dismiss}>
              Skip
            </Button>
          ) : null}
          <div className="ml-auto flex flex-wrap items-center justify-end gap-2">
            {!factsLoaded ? (
              <Button
                type="button"
                variant="ghost"
                onClick={() => onOpenSettings("setup")}
              >
                Open provider setup
              </Button>
            ) : null}
            <Button
              type="button"
              data-testid="setup-guide-next"
              onClick={target ? runTarget : step === "done" ? () => onOpenChange(false) : getStarted}
            >
              {target ? "Open" : step === "done" ? "Finish" : "Get Started"}
            </Button>
          </div>
        </footer>
      </DialogContent>
    </Dialog>
  );
}
