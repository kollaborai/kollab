import { ApiError } from "@/api";

export function mcpSettingsError(error: unknown, fallback: string): string {
  const body = error instanceof ApiError && error.body && typeof error.body === "object"
    ? error.body as { detail?: unknown } : null;
  if (error instanceof ApiError && error.status === 503 && (
    body?.detail === "Could not securely store the MCP URL query" ||
    body?.detail === "The secure MCP URL query is unavailable"
  )) {
    return "Could not save the server URL securely. Unlock credential storage and try again.";
  }
  return fallback;
}
