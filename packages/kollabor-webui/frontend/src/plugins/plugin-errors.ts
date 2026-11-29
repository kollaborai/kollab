import type { RootOptions } from "react-dom/client";

export const SAFE_PLUGIN_ACTION_ERROR = "The plugin action failed. Check the browser console for redacted details.";
export const SAFE_PLUGIN_SETTINGS_ERROR = "Could not complete this plugin settings action. Check the browser console for redacted details.";

const URL_CREDENTIALS = /\b([A-Za-z][A-Za-z0-9+.-]*:\/\/)[^/@\s]+@/gi;
const FILE_URL = /\bfile:\/\/[^\s"'<>]*/gi;
const URL_QUERY_OR_FRAGMENT = /\b([A-Za-z][A-Za-z0-9+.-]*:\/\/[^\s"'<>?#]+)(?:[?#][^\s"'<>]*)?/gi;
const ABSOLUTE_FILESYSTEM_PATH = /(?:(['"])(?:~|\/(?!\/)|[A-Za-z]:[\\/])[^'"]*\1|(?<![A-Za-z0-9._~:/-])(?:~|\/(?!\/)|[A-Za-z]:[\\/])[^\s'"]*)/g;
const AUTH_SCHEME = /\b(?:bearer|basic)\s+([^\s,;]+)/gi;
const AUTH_SCHEME_ASSIGNMENT = /\b(?:proxy-authorization|authorization|token)\b\s*[:=]\s*(?:bearer|basic)\s+[^\s,;]+/i;
const COOKIE_HEADER = /((?:^|[^A-Za-z0-9])(?:set-cookie|cookie)(?![A-Za-z0-9_])\s*:\s*)[^\r\n]*/i;
const COOKIE_HEADERS = new RegExp(COOKIE_HEADER.source, "gim");
const SESSION_ASSIGNMENT = /((?:^|[^A-Za-z0-9])session(?![A-Za-z0-9_])\s*[:=]\s*)(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s,;]+)/i;
const SESSION_ASSIGNMENTS = new RegExp(SESSION_ASSIGNMENT.source, "gi");
const PRIVATE_KEY_PEM_BLOCK = /-----BEGIN ((?:[A-Z0-9]+ )*PRIVATE KEY)-----[\s\S]*?-----END \1-----/i;
const PRIVATE_KEY_PEM_BLOCKS = new RegExp(PRIVATE_KEY_PEM_BLOCK.source, "gi");
const SECRET_VALUES = [
  /\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9_-]{16,}\b/i,
  /\bsecret[-_]token[-_][A-Za-z0-9_-]{3,}\b/i,
  /\bsk-[A-Za-z0-9_-]{20,}\b/i,
  /\bxox[abprs]-[A-Za-z0-9-]{20,}\b/i,
  /\bxapp-[A-Za-z0-9-]{20,}\b/i,
  /\b[gG][hH][pP][oO][uU][sS][rR]_(?:[A-Za-z0-9_-]{20,}|(?!([A-Za-z0-9_-])\1{18}\b)[A-Za-z0-9_-]{19})\b/,
  /\bgithub_pat_[A-Za-z0-9_-]{20,}\b/i,
  /\bglpat-[A-Za-z0-9_-]{20,}\b/i,
  /\b(?:AKIA|ASIA)[A-Z0-9]{16}\b/,
  /\bAIza[A-Za-z0-9_-]{34,35}\b/,
  /\bnpm_[A-Za-z0-9_-]{20,}\b/i,
  /\bhf_[A-Za-z0-9_-]{20,}\b/i,
  /\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{7,}\.[A-Za-z0-9_-]{8,}\b/,
] as const;
const SENSITIVE_KEY_NAME = String.raw`(?:api[ _-]?key|(?:oauth[ _-]?)?client[ _-]?(?:key|secret|token)|(?:private|signing|encryption|ssh|secret|access|master)[ _-]?key|access[_-]?token|refresh[_-]?token|token|secret|passphrase|passwd|pwd|password|credential|authorization|bearer)`;
const SENSITIVE_ASSIGNMENT = new RegExp(
  String.raw`((?:^|[^A-Za-z0-9])(?:"${SENSITIVE_KEY_NAME}(?:[_-][A-Za-z0-9]+)*"|${SENSITIVE_KEY_NAME}(?:[_-][A-Za-z0-9]+)*)(?![A-Za-z0-9_])\s*[:=]\s*)(?:(?:bearer|basic)\s+)?("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s,;]+)`,
  "gi",
);
const SAFE_TEXT_VALUES = new Set(["budget", "length", "required", "status"]);

function isAuthCredential(value: string): boolean {
  return value.length >= 24 || (value.length >= 6 && /\d/.test(value));
}

/** Check the shared plugin text rules used by inventory normalization and error logging. */
export function containsSensitiveText(value: string, allowSafeValues = false): boolean {
  if (
    SECRET_VALUES.some((pattern) => pattern.test(value)) ||
    PRIVATE_KEY_PEM_BLOCK.test(value) ||
    COOKIE_HEADER.test(value) ||
    SESSION_ASSIGNMENT.test(value) ||
    AUTH_SCHEME_ASSIGNMENT.test(value)
  ) return true;
  for (const match of value.matchAll(AUTH_SCHEME)) {
    if (isAuthCredential(match[1] ?? "")) return true;
  }
  for (const match of value.matchAll(SENSITIVE_ASSIGNMENT)) {
    const assigned = (match[2] ?? "").replace(/^(?:"([\s\S]*)"|'([\s\S]*)')$/, "$1$2").replace(/[.!?]+$/, "").toLowerCase();
    if (allowSafeValues && SAFE_TEXT_VALUES.has(assigned)) continue;
    return true;
  }
  return false;
}

const UNPRINTABLE_PLUGIN_ERROR = "Unprintable plugin error";

/** Describe thrown values without invoking their coercion or trusting property access. */
export function describePluginError(error: unknown, includeStack = false): string {
  try {
    if (typeof error === "string") return error;
    if (error === null) return "null";
    if (typeof error === "undefined") return "undefined";
    if (typeof error === "number" || typeof error === "boolean" || typeof error === "bigint") return `${error}`;
    if (typeof error === "symbol") return "A symbol was thrown";

    const value = error as { name?: unknown; message?: unknown; stack?: unknown };
    const message = value.message;
    if (typeof message !== "string") return UNPRINTABLE_PLUGIN_ERROR;
    if (!includeStack) return message;
    const name = value.name;
    const detail = typeof name === "string" && name ? `${name}: ${message}` : message;
    const stack = includeStack ? value.stack : undefined;
    return typeof stack === "string" && stack ? `${detail}\n${stack}` : detail;
  } catch {
    return UNPRINTABLE_PLUGIN_ERROR;
  }
}

/** Explain the surface that failed without exposing renderer-provided text. */
export function pluginRenderFailureMessage(renderer: string): string {
  const surface = renderer.startsWith("tool:")
    ? "tool card renderer"
    : renderer.startsWith("tag:")
      ? "inline tag renderer"
      : renderer.startsWith("view:")
        ? "chat view renderer"
        : renderer.startsWith("page-tab:")
          ? "page tab renderer"
          : renderer.startsWith("modal-tab:")
            ? "modal tab renderer"
            : renderer === "settings"
              ? "settings renderer"
              : "renderer";
  return `This plugin's ${surface} failed to render. Check the browser console for details. Sensitive values are redacted.`;
}

/** Keep credential-shaped values out of the browser log while retaining useful failure context. */
export function redactPluginError(error: unknown): string {
  const redacted = describePluginError(error, true)
    .replace(URL_CREDENTIALS, "$1[redacted]@")
    .replace(FILE_URL, "[path]")
    .replace(URL_QUERY_OR_FRAGMENT, "$1")
    .replace(PRIVATE_KEY_PEM_BLOCKS, "[redacted]")
    .replace(COOKIE_HEADERS, "$1[redacted]")
    .replace(SESSION_ASSIGNMENTS, "$1[redacted]")
    .replace(SENSITIVE_ASSIGNMENT, "$1[redacted]")
    .replace(AUTH_SCHEME, "[redacted]")
    .replace(ABSOLUTE_FILESYSTEM_PATH, "[path]");
  return SECRET_VALUES.reduce(
    (current, pattern) => current.replace(
      new RegExp(pattern.source, `${pattern.flags}g`),
      "[redacted]",
    ),
    redacted,
  );
}

/** Log plugin failure details only after redacting them; plugin output never goes straight to the console. */
export function logPluginFailure(
  plugin: string,
  action: string,
  error: unknown,
  componentStack?: string | null,
): void {
  const message = `${redactPluginError(plugin)} ${redactPluginError(action)}`;
  if (componentStack) console.error(message, redactPluginError(error), redactPluginError(componentStack));
  else console.error(message, redactPluginError(error));
}

/** Keep React root diagnostics on the same redacted path as plugin failures. */
export const REDACTED_ROOT_ERROR_OPTIONS: RootOptions = {
  onCaughtError(error, errorInfo) {
    logPluginFailure("Kollab", "caught React error", error, errorInfo.componentStack);
  },
  onUncaughtError(error, errorInfo) {
    logPluginFailure("Kollab", "uncaught React error", error, errorInfo.componentStack);
  },
  onRecoverableError(error, errorInfo) {
    logPluginFailure("Kollab", "recoverable React error", error, errorInfo.componentStack);
  },
};
