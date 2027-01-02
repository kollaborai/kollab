import { nativeNotifications } from "./notifications";
import { appRelink, phoneAppLinkBridge } from "./loader/app-shell";

/** Shown before an offline unpair: the computer keeps its record of this phone. */
export const OFFLINE_UNPAIR_MESSAGE =
  "Your computer is offline. This phone's saved data is erased now, but the computer keeps this phone in its list until you remove it there (Settings > PhoneLink).";
const KOLLAB_DATABASES = [
  "kollab-phonelink-keys",
  "kollab-phonelink-app",
  "kollab-chat-rows-v1",
  "kollab:webui:composer-attachments:v1",
];

function deleteDatabase(factory: IDBFactory, name: string): Promise<void> {
  return new Promise((resolve, reject) => {
    try {
      const request = factory.deleteDatabase(name);
      request.onsuccess = () => resolve();
      request.onerror = () => reject(request.error ?? new Error(`Could not delete ${name}.`));
      request.onblocked = () => reject(new Error(`Close other Kollab tabs to erase ${name}.`));
    } catch (error) {
      reject(error);
    }
  });
}

async function eraseIndexedDatabases(factory: IDBFactory): Promise<void> {
  const names = new Set(KOLLAB_DATABASES);
  const withDatabases = factory as IDBFactory & {
    databases?: () => Promise<Array<{ name?: string }>>;
  };
  if (typeof withDatabases.databases === "function") {
    try {
      const databases = await withDatabases.databases();
      for (const database of databases)
        if (database.name?.toLowerCase().startsWith("kollab"))
          names.add(database.name);
    } catch {
      // Known Kollab stores are still deleted on browsers without a usable enumerator.
    }
  }
  const results = await Promise.allSettled(
    [...names].map((name) => deleteDatabase(factory, name)),
  );
  const errors = results
    .filter((result): result is PromiseRejectedResult => result.status === "rejected")
    .map((result) => result.reason);
  if (errors.length)
    throw new Error("Kollab could not erase every saved database. Close other Kollab tabs and try again.");
}

/** Revoke the connected phone when possible, then erase its browser-side state. */
export async function erasePhoneData(online: boolean): Promise<void> {
  const bridge = phoneAppLinkBridge();
  if (online) {
    if (!bridge) throw new Error("PhoneLink is not ready to unpair this phone.");
    await bridge.unpair();
  }

  try { await nativeNotifications()?.forget?.(); } catch { /* Continue erasing the phone. */ }

  const failures: unknown[] = [];
  try {
    bridge?.closeTransport();
  } catch (error) {
    failures.push(error);
  }

  const clearStorage = () => {
    try {
      localStorage.clear();
    } catch (error) {
      failures.push(error);
    }
    try {
      sessionStorage.clear();
    } catch (error) {
      failures.push(error);
    }
  };
  clearStorage();
  if (typeof indexedDB !== "undefined") {
    try {
      await eraseIndexedDatabases(indexedDB);
    } catch (error) {
      failures.push(error);
    }
  }
  if (typeof caches !== "undefined") {
    try {
      await Promise.all((await caches.keys()).map((name) => caches.delete(name)));
    } catch (error) {
      failures.push(error);
    }
  }

  clearStorage(); // the app is still open, so it may have saved something since
  window.addEventListener("pagehide", clearStorage); // the app lock saves the time when the page closes

  if (failures.length)
    throw new Error("Kollab could not erase all saved data on this phone. Close other Kollab tabs and try again.");

  const relink = appRelink();
  if (relink) relink();
  else window.location.reload();
}
