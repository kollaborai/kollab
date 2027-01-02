export type BiometricSettings = {
  requireAppUnlock: boolean;
  requireCommandApproval: boolean;
};

export type BiometricStatus = {
  isAvailable: boolean;
  biometryType: number;
  error?: string;
};

export type BiometricAuthenticator = {
  checkStatus: () => Promise<BiometricStatus>;
  authenticate: (
    reason: string,
    options: { allowDeviceCredential: boolean },
  ) => Promise<void>;
};

export type PhoneAppCover = "snapshot" | "locked" | null;

export const BIOMETRIC_SETTINGS_KEY = "kollab.phone.security.1";
export const APP_HIDDEN_AT_KEY = "kollab.phone.hidden-at.1";
export const APP_LOCK_DELAY_MS = 5 * 60 * 1000;

type StorageLike = Pick<Storage, "getItem" | "setItem" | "removeItem">;

const TOUCH_ID_BIOMETRY_TYPE = 1;

const nativeAuthenticator: BiometricAuthenticator = {
  async checkStatus() {
    const { checkStatus } = await import("@tauri-apps/plugin-biometric");
    return checkStatus();
  },
  async authenticate(reason, options) {
    const { authenticate } = await import("@tauri-apps/plugin-biometric");
    await authenticate(reason, options);
  },
};

let testAuthenticator: BiometricAuthenticator | null = null;
let statusRequest: Promise<BiometricStatus> | null = null;

function storageAvailable(): StorageLike | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

function activeAuthenticator(): BiometricAuthenticator {
  return testAuthenticator ?? nativeAuthenticator;
}

function biometricStatus(): Promise<BiometricStatus> {
  if (!statusRequest) {
    statusRequest = activeAuthenticator().checkStatus().catch((error: unknown) => {
      statusRequest = null;
      throw error;
    });
  }
  return statusRequest;
}

/** Replace the native bridge in tests; passing null restores the real plugin. */
export function setAuthenticatorForTests(authenticator: BiometricAuthenticator | null): void {
  testAuthenticator = authenticator;
  statusRequest = null;
}

export function defaultBiometricSettings(storeBuild: boolean): BiometricSettings {
  return {
    requireAppUnlock: storeBuild,
    requireCommandApproval: storeBuild,
  };
}

export function readBiometricSettings(
  storeBuild = __KOLLAB_STORE_BUILD__,
  storage: StorageLike | null = storageAvailable(),
): BiometricSettings {
  const defaults = defaultBiometricSettings(storeBuild);
  if (!storage) return defaults;
  try {
    const stored = storage.getItem(BIOMETRIC_SETTINGS_KEY);
    if (!stored) return defaults;
    const value: unknown = JSON.parse(stored);
    if (!value || typeof value !== "object" || Array.isArray(value)) return defaults;
    const record = value as Partial<BiometricSettings>;
    return {
      requireAppUnlock: typeof record.requireAppUnlock === "boolean"
        ? record.requireAppUnlock
        : defaults.requireAppUnlock,
      requireCommandApproval: typeof record.requireCommandApproval === "boolean"
        ? record.requireCommandApproval
        : defaults.requireCommandApproval,
    };
  } catch {
    return defaults;
  }
}

export function saveBiometricSettings(
  settings: BiometricSettings,
  storage: StorageLike | null = storageAvailable(),
): void {
  if (!storage) return;
  try {
    storage.setItem(BIOMETRIC_SETTINGS_KEY, JSON.stringify(settings));
  } catch {
    // Settings are local preferences. The secure gate still fails closed.
  }
}

export type BiometricLabel = "Face ID" | "Touch ID" | "Fingerprint";

/** The platform's own name. Without a status, or with none of the two on an iPhone, that is Face ID. */
export function biometricLabelFromStatus(status?: BiometricStatus): BiometricLabel {
  // Android reports a face as type 2 too, but its settings say Fingerprint.
  if (isAndroid()) return "Fingerprint";
  return status?.biometryType === TOUCH_ID_BIOMETRY_TYPE ? "Touch ID" : "Face ID";
}

function isAndroid(): boolean {
  return typeof navigator !== "undefined" && /Android/i.test(navigator.userAgent);
}

export async function biometricLabel(): Promise<BiometricLabel> {
  try {
    return biometricLabelFromStatus(await biometricStatus());
  } catch {
    return biometricLabelFromStatus();
  }
}

/** Ask the OS to authenticate. A successful device passcode/PIN is accepted too. */
export async function requireUnlock(reason: string): Promise<void> {
  try {
    await activeAuthenticator().authenticate(reason, { allowDeviceCredential: true });
  } catch (error) {
    // A phone without a passcode has nothing to check. Refusing would lock its owner out for good.
    if ((error as { code?: unknown } | null)?.code !== "passcodeNotSet") throw error;
  }
}

export class BiometricApprovalRequiredError extends Error {
  readonly label: BiometricLabel;

  constructor(label: BiometricLabel) {
    super(`Approval needs ${label}.`);
    this.name = "BiometricApprovalRequiredError";
    this.label = label;
  }
}

export function isBiometricApprovalRequiredError(error: unknown): error is BiometricApprovalRequiredError {
  return error instanceof BiometricApprovalRequiredError;
}

export function isBiometricApprovalRequired(
  settings: BiometricSettings = readBiometricSettings(),
  storeBuild = __KOLLAB_STORE_BUILD__,
): boolean {
  return storeBuild && settings.requireCommandApproval;
}

/** Authenticate an approval, throwing a retryable error if authentication is cancelled or fails. */
export async function requireApprovalAuthentication(
  enabled = isBiometricApprovalRequired(),
  reason = "Approve this command",
): Promise<void> {
  if (!enabled) return;
  const label = await biometricLabel();
  try {
    await requireUnlock(reason);
  } catch {
    throw new BiometricApprovalRequiredError(label);
  }
}

function readHiddenAt(storage: StorageLike | null): number | null {
  if (!storage) return null;
  try {
    const stored = storage.getItem(APP_HIDDEN_AT_KEY);
    if (stored === null) return null;
    const value = Number(stored);
    return Number.isFinite(value) && value >= 0 ? value : null;
  } catch {
    return null;
  }
}

function writeHiddenAt(storage: StorageLike | null, value: number | null): void {
  if (!storage) return;
  try {
    if (value === null) storage.removeItem(APP_HIDDEN_AT_KEY);
    else storage.setItem(APP_HIDDEN_AT_KEY, String(value));
  } catch {
    // Keep the in-memory timer working when localStorage is not available.
  }
}

export function shouldLockOnPhoneAppStart(
  now = Date.now(),
  storage: StorageLike | null = storageAvailable(),
  settings = readBiometricSettings(),
): boolean {
  const hiddenAt = readHiddenAt(storage);
  return settings.requireAppUnlock && hiddenAt !== null && now - hiddenAt >= APP_LOCK_DELAY_MS;
}

export function createPhoneAppLockController({
  now = Date.now,
  appLockEnabled,
  onCover,
  onLock,
  storage = storageAvailable(),
  initiallyLocked,
}: {
  now?: () => number;
  appLockEnabled: () => boolean;
  onCover: (cover: PhoneAppCover) => void;
  onLock: (locked: boolean) => void;
  storage?: StorageLike | null;
  initiallyLocked?: boolean;
}) {
  let hiddenAt = readHiddenAt(storage);
  let locked = initiallyLocked ?? (
    hiddenAt !== null && appLockEnabled() && now() - hiddenAt >= APP_LOCK_DELAY_MS
  );

  return {
    onHidden() {
      if (hiddenAt === null) {
        hiddenAt = now();
        writeHiddenAt(storage, hiddenAt);
      }
      // This synchronous attribute is painted by CSS before React's state
      // update, obscuring the page during the OS app-switcher snapshot.
      onCover("snapshot");
    },
    onVisible() {
      if (hiddenAt === null) {
        onCover(locked ? "locked" : null);
        return;
      }
      const nextLocked = locked || (
        appLockEnabled() && now() - hiddenAt >= APP_LOCK_DELAY_MS
      );
      // A locked app keeps the time, so closing it and opening it again does not skip the lock.
      if (!nextLocked) {
        hiddenAt = null;
        writeHiddenAt(storage, null);
      }
      locked = nextLocked;
      onLock(locked);
      onCover(locked ? "locked" : null);
    },
    unlock() {
      hiddenAt = null;
      locked = false;
      writeHiddenAt(storage, null);
      onLock(false);
      onCover(null);
    },
    isLocked() {
      return locked;
    },
  };
}

let phoneLocked = false;
let unlockWaiters: Array<() => void> = [];
export function setPhoneLocked(locked: boolean): void {
  phoneLocked = locked;
  if (!locked) { const waiters = unlockWaiters; unlockWaiters = []; waiters.forEach((resolve) => resolve()); }
}
export function whenPhoneUnlocked(): Promise<void> {
  return phoneLocked ? new Promise((resolve) => { unlockWaiters.push(resolve); }) : Promise.resolve();
}
