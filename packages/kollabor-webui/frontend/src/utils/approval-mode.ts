export const APPROVAL_MODE_OPTIONS = [
  { value: "confirm_all", label: "Confirm All" },
  { value: "default", label: "Default" },
  { value: "auto_approve_edits", label: "Auto-Approve Edits" },
  { value: "trust_all", label: "Trust All" },
] as const;

type ApprovalMode = (typeof APPROVAL_MODE_OPTIONS)[number]["value"];

const MODE_BY_ORDINAL: Record<string, ApprovalMode> = {
  "1": "default",
  "2": "confirm_all",
  "3": "auto_approve_edits",
  "4": "trust_all",
};

const APPROVAL_MODE_LABELS: Record<ApprovalMode, string> =
  Object.fromEntries(
    APPROVAL_MODE_OPTIONS.map(({ value, label }) => [value, label]),
  ) as Record<ApprovalMode, string>;

function titleizeMode(value: string): string {
  return value
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

export function normalizeApprovalMode(value: unknown): string {
  // The engine sends nothing when it could not read the mode. Naming a real one would be a guess.
  const raw = String(value ?? "") || "unknown";
  return MODE_BY_ORDINAL[raw] ?? raw.toLowerCase();
}

/** Whether an agent in the mode `next` asks a person less often than in `current`. The options go from strict to loose. */
export function asksLessOften(next: string, current: string): boolean {
  const rank = (mode: string) => APPROVAL_MODE_OPTIONS.findIndex(({ value }) => value === mode);
  return rank(next) > rank(current);
}

export function formatApprovalMode(value: unknown): string {
  const normalized = normalizeApprovalMode(value);
  return (
    APPROVAL_MODE_LABELS[normalized as ApprovalMode] ??
    titleizeMode(normalized)
  );
}
