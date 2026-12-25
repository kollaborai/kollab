import { ApiError } from "@/api";

export function mcpSettingsError(error: unknown, fallback: string): string {
  const body = error instanceof ApiError && error.body && typeof error.body === "object"
    ? error.body as { detail?: unknown } : null;
  if (error instanceof ApiError && error.status === 403 && body?.detail === "Set up the client registration on the computer running Kollab.") {
    return body.detail;
  }
  if (error instanceof ApiError && error.status === 503 && (
    body?.detail === "Could not securely store the MCP URL query" ||
    body?.detail === "The secure MCP URL query is unavailable"
  )) {
    return "Could not save the server URL securely. Unlock credential storage and try again.";
  }
  if (error instanceof ApiError && error.status === 503 && body?.detail === "MCP credential storage is unavailable") {
    return "Could not save the client registration securely. Unlock credential storage and try again.";
  }
  if (error instanceof ApiError && error.status === 503 && body?.detail === "MCP connection coordination is unavailable") {
    return "Kollab could not access local connection storage. Check permissions and try again.";
  }
  if (error instanceof ApiError && error.status === 409 && body?.detail === "Disconnect active MCP sessions before changing the server") {
    return "Disconnect this server from all agents, then try again.";
  }
  if (error instanceof ApiError && error.status === 409 && body?.detail === "Remove the saved MCP sign-in before changing the server") {
    return "This server may have a saved sign-in. Removing it is not available yet.";
  }
  if (error instanceof ApiError && error.status === 409 && body?.detail === "MCP server settings changed. Reload and try again.") {
    return "Server settings changed. Reopen Edit and try again.";
  }
  if (error instanceof ApiError && error.status === 409 && body?.detail === "MCP sign-in is busy. Try again after it finishes.") {
    return "Sign-in is in progress. Try again after it finishes.";
  }
  if (error instanceof ApiError && error.status === 409 && (
    body?.detail === "Remove the registered client before changing the server URL" ||
    body?.detail === "Remove the registered client before changing the transport" ||
    body?.detail === "Remove the registered client before deleting the server"
  )) {
    return "This server has a saved client registration. Removing it to change or delete the server is not available yet.";
  }
  return fallback;
}
