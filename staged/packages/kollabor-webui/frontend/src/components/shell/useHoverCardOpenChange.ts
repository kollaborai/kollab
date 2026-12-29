import { useLayoutEffect, useRef } from "react";

/** Ignore Radix open timers that survive the hover card's unmount. */
export function useHoverCardOpenChange(onOpenChange: (open: boolean) => void) {
  const mounted = useRef(false);
  useLayoutEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  return (open: boolean) => {
    if (mounted.current) onOpenChange(open);
  };
}
