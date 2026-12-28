import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { FocusScope } from "radix-ui/internal";
import { Button } from "@/components/ui/button";
import { KollabLogo } from "@/components/icons/kollab-logo";
import { inStoreDemo } from "@/utils/page-route";
import {
  createPhoneAppLockController,
  setPhoneLocked,
  readBiometricSettings,
  requireUnlock,
  shouldLockOnPhoneAppStart,
  type PhoneAppCover,
} from "./biometric";

export function PhoneAppSecurityBoundary({ children }: { children: ReactNode }) {
  // The demo is sample data. Locking it would also lock a computer that is paired right after it (#3396).
  if (!__KOLLAB_STORE_BUILD__ || inStoreDemo(window.location.search)) return children;
  return <PhoneAppSecurityBoundaryContent>{children}</PhoneAppSecurityBoundaryContent>;
}

function PhoneAppSecurityBoundaryContent({ children }: { children: ReactNode }) {
  const [locked, setLocked] = useState(() => { const initial = shouldLockOnPhoneAppStart(); setPhoneLocked(initial); return initial; });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const controller = useRef<ReturnType<typeof createPhoneAppLockController> | null>(null);
  const initiallyLocked = useRef(locked);
  const lockScreenDrawn = useRef(false);

  const onCover = useCallback((next: PhoneAppCover) => {
    // Keep the synchronous CSS cover until React has committed the lock
    // screen; the layout effect below then reveals only that screen.
    if (next === "snapshot" || (next === "locked" && !lockScreenDrawn.current)) {
      document.documentElement.setAttribute("data-biometric-cover", "snapshot");
    } else {
      document.documentElement.removeAttribute("data-biometric-cover");
    }
  }, []);

  useLayoutEffect(() => {
    lockScreenDrawn.current = locked;
    if (locked && document.visibilityState !== "hidden") {
      document.documentElement.removeAttribute("data-biometric-cover");
    }
  }, [locked]);

  useEffect(() => {
    const appLock = createPhoneAppLockController({
      appLockEnabled: () => readBiometricSettings(true).requireAppUnlock,
      onCover,
      onLock: (value) => { setPhoneLocked(value); setLocked(value); },
      initiallyLocked: initiallyLocked.current,
    });
    controller.current = appLock;
    const onHidden = () => { setPhoneLocked(true); appLock.onHidden(); };
    const onVisible = () => {
      if (document.visibilityState !== "hidden") appLock.onVisible();
    };
    const onVisibilityChange = () => {
      if (document.visibilityState === "hidden") onHidden();
      else appLock.onVisible();
    };

    document.addEventListener("visibilitychange", onVisibilityChange);
    window.addEventListener("pagehide", onHidden);
    window.addEventListener("pageshow", onVisible);
    window.addEventListener("focus", onVisible);
    if (document.visibilityState === "hidden") onHidden();
    else appLock.onVisible();

    return () => {
      document.removeEventListener("visibilitychange", onVisibilityChange);
      window.removeEventListener("pagehide", onHidden);
      window.removeEventListener("pageshow", onVisible);
      window.removeEventListener("focus", onVisible);
      document.documentElement.removeAttribute("data-biometric-cover");
      controller.current = null;
    };
  }, [onCover]);

  const unlock = async () => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await requireUnlock("Unlock Kollab");
      controller.current?.unlock();
      setLocked(false);
      onCover(null);
    } catch {
      setError("Couldn’t unlock Kollab. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="contents" aria-hidden={locked || undefined} inert={locked || undefined}>
        {children}
      </div>
      {/* Next to the app, where dialogs and drawers open too: from inside the app the lock can not cover them (#3630). */}
      {locked ? createPortal(<BiometricLockScreen busy={busy} error={error} onUnlock={() => void unlock()} />, document.body) : null}
    </>
  );
}

// The screen takes the keyboard, not its button: that would draw a ring around the button.
const takeFocus = (event: Event) => {
  event.preventDefault();
  (event.currentTarget as HTMLElement).focus();
};

export function BiometricLockScreen({
  busy = false,
  error = "",
  onUnlock,
}: {
  busy?: boolean;
  error?: string;
  onUnlock: () => void;
}) {
  return (
    // An open dialog takes the keyboard back from everything that is not in Radix's stack of focus scopes.
    <FocusScope.Root asChild trapped loop onMountAutoFocus={takeFocus}>
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="phone-biometric-lock-title"
        data-app-lock
        // An open dialog hides the page beside it from screen readers, switches off touches there, and closes on one.
        data-radix-aria-hidden-exclude
        onPointerDown={(event) => event.stopPropagation()}
        className="pointer-events-auto fixed inset-0 z-[2147483646] flex min-h-dvh items-center justify-center bg-background px-6 pt-[calc(1.5rem+var(--safe-top))] pb-[calc(1.5rem+var(--safe-bottom))] text-center outline-none"
      >
        <div className="flex w-full max-w-sm flex-col items-center gap-6">
          <KollabLogo className="h-16 w-28 text-highlight" />
          <h1 id="phone-biometric-lock-title" className="text-lg font-semibold">
            Kollab is locked.
          </h1>
          <Button type="button" className="min-h-11 min-w-28" disabled={busy} onClick={onUnlock}>
            {busy ? "Unlocking…" : "Unlock"}
          </Button>
          {error ? <p role="status" className="text-destructive text-sm">{error}</p> : null}
        </div>
      </section>
    </FocusScope.Root>
  );
}
