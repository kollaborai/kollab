import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { KollabLogo } from "@/components/icons/kollab-logo";
import { inStoreDemo } from "@/utils/page-route";
import {
  createPhoneAppLockController,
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
  const [locked, setLocked] = useState(() => shouldLockOnPhoneAppStart());
  const [cover, setCoverState] = useState<PhoneAppCover>(locked ? "locked" : null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const controller = useRef<ReturnType<typeof createPhoneAppLockController> | null>(null);
  const initiallyLocked = useRef(locked);
  const committedLocked = useRef(false);

  const onCover = useCallback((next: PhoneAppCover) => {
    if (next === "locked" && committedLocked.current && document.visibilityState !== "hidden") {
      document.documentElement.removeAttribute("data-biometric-cover");
      setCoverState("locked");
      return;
    }
    if (next === "snapshot" || next === "locked") {
      // Keep the synchronous CSS cover until React has committed the lock
      // screen; the layout effect below then reveals only that screen.
      document.documentElement.setAttribute("data-biometric-cover", "snapshot");
      setCoverState("snapshot");
      return;
    }
    document.documentElement.removeAttribute("data-biometric-cover");
    setCoverState(null);
  }, []);

  useLayoutEffect(() => {
    committedLocked.current = locked;
    const root = document.documentElement;
    if (locked && cover === "snapshot" && document.visibilityState !== "hidden") {
      root.removeAttribute("data-biometric-cover");
      setCoverState("locked");
    } else if (cover === "snapshot") {
      root.setAttribute("data-biometric-cover", "snapshot");
    } else {
      root.removeAttribute("data-biometric-cover");
    }
  }, [cover, locked]);

  useEffect(() => {
    const appLock = createPhoneAppLockController({
      appLockEnabled: () => readBiometricSettings(true).requireAppUnlock,
      onCover,
      onLock: setLocked,
      initiallyLocked: initiallyLocked.current,
    });
    controller.current = appLock;
    const onHidden = () => appLock.onHidden();
    const onVisible = () => {
      if (document.visibilityState !== "hidden") appLock.onVisible();
    };
    const onVisibilityChange = () => {
      if (document.visibilityState === "hidden") appLock.onHidden();
      else appLock.onVisible();
    };

    document.addEventListener("visibilitychange", onVisibilityChange);
    window.addEventListener("pagehide", onHidden);
    window.addEventListener("pageshow", onVisible);
    window.addEventListener("focus", onVisible);
    if (document.visibilityState === "hidden") appLock.onHidden();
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
      {locked ? <BiometricLockScreen busy={busy} error={error} onUnlock={() => void unlock()} /> : null}
    </>
  );
}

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
    <section
      role="dialog"
      aria-modal="true"
      aria-labelledby="phone-biometric-lock-title"
      className="fixed inset-0 z-[2147483646] flex min-h-dvh items-center justify-center bg-background px-6 pt-[calc(1.5rem+var(--safe-top))] pb-[calc(1.5rem+var(--safe-bottom))] text-center"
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
  );
}
