import type { CSSProperties } from "react";

/** A door with sound coming off it: knocks (#3075). Filled, on the 24px grid of the app's other icons. */
export function KnockFilled({ className, style }: { className?: string; style?: CSSProperties }) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" className={className} style={style}>
      <path
        fillRule="evenodd"
        d="M3 5a2.5 2.5 0 0 1 2.5-2.5h5A2.5 2.5 0 0 1 13 5v15.5a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5Zm7 8a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z"
      />
      <path d="M16 8.5a5 5 0 0 1 0 7M19 5.5a9 9 0 0 1 0 13" fill="none" stroke="currentColor" strokeWidth={1.9} strokeLinecap="round" />
    </svg>
  );
}
