import { useEffect, useState } from "react";

/** Settings toast that hides itself after `ms`, as the approved design's toasts do (6 s). */
export function useTimedToast<T>(ms = 6000) {
  const [toast, setToast] = useState<T | null>(null);
  useEffect(() => {
    if (toast === null) return;
    const timer = window.setTimeout(() => setToast(null), ms);
    return () => window.clearTimeout(timer);
  }, [toast, ms]);
  return [toast, setToast] as const;
}
