export const APP_API_VERSION = 1;
// The store app needs a computer that sends the version handshake (API 1).
export const MIN_HOST_API = 1;
// The first release whose computer sends api_version 1. Raise both together.
export const MIN_HOST_VERSION = "0.33.0";
export const APP_STORE_ID = "";
export const ANDROID_STORE_URL =
  "https://play.google.com/store/apps/details?id=ai.kollabor.kollab";
export const APP_STORE_SUPPORT_URL = "https://kollabor.ai/support";
export const appTooOldMessage =
  "Update Kollab in the App Store to keep using this computer.";

export type VersionGateOutcome = "compatible" | "host-too-old" | "app-too-old";
export type StorePlatform = "ios" | "android" | "other";

export type HostVersionHello = {
  api_version?: unknown;
  min_client_api?: unknown;
  kollab_version?: unknown;
  features?: unknown;
  error_code?: unknown;
};

export type VersionGateResult = {
  outcome: VersionGateOutcome;
  hostApiVersion: number;
  minClientApi: number;
  kollabVersion: string;
  features: string[];
};

function apiNumber(value: unknown, fallback: number): number {
  return Number.isSafeInteger(value) && (value as number) >= 0
    ? (value as number)
    : fallback;
}

export function evaluateVersionGate(
  hostHello: HostVersionHello,
  options: { appApiVersion?: number; minHostApi?: number } = {},
): VersionGateResult {
  const hostApiVersion = apiNumber(hostHello.api_version, 0);
  const minClientApi = apiNumber(hostHello.min_client_api, 0);
  const kollabVersion =
    typeof hostHello.kollab_version === "string" && hostHello.kollab_version.trim()
      ? hostHello.kollab_version.trim()
      : "unknown";
  const features = Array.isArray(hostHello.features)
    ? hostHello.features.filter(
        (feature): feature is string => typeof feature === "string" && feature.length > 0,
      )
    : [];
  const appApiVersion = options.appApiVersion ?? APP_API_VERSION;
  const minHostApi = options.minHostApi ?? MIN_HOST_API;
  const outcome: VersionGateOutcome =
    appApiVersion < minClientApi
      ? "app-too-old"
      : hostApiVersion < minHostApi
        ? "host-too-old"
        : "compatible";
  return { outcome, hostApiVersion, minClientApi, kollabVersion, features };
}

export function hostHas(features: readonly string[], feature: string): boolean {
  return features.includes(feature);
}

export function hostTooOldMessage(kollabVersion: string): string {
  const runs =
    kollabVersion === "unknown"
      ? "Your computer runs an older version of Kollab."
      : `Your computer runs Kollab ${kollabVersion}.`;
  return `${runs} This app needs ${MIN_HOST_VERSION} or later. Open Kollab on your computer and press Update Now, then try again.`;
}

export function detectStorePlatform(userAgent: string): StorePlatform {
  if (/iPhone|iPad|iPod/i.test(userAgent)) return "ios";
  if (/Android/i.test(userAgent)) return "android";
  return "other";
}

export function storeUpdateUrl(platform: StorePlatform): string {
  if (platform === "android") return ANDROID_STORE_URL;
  if (platform === "ios" && APP_STORE_ID) {
    return `https://apps.apple.com/app/id${APP_STORE_ID}`;
  }
  // The App Store listing ID is not assigned yet, so iOS uses Kollab support.
  return APP_STORE_SUPPORT_URL;
}
