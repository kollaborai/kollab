import { useState, useSyncExternalStore } from "react";
import type { EngineApi } from "@/api";
import { dockKey, readDock } from "@/components/shell/agent-dock";
import { readRooms, roomKey } from "@/components/shell/agent-rooms";
import { createDockSync, type DockSnapshot } from "@/components/shell/dock-sync";
import { inPhoneApp } from "@/utils/page-route";

function existingDock() {
  // A PhoneLink origin can serve more than one computer. Never import a
  // different computer's browser data when pairing or switching computers.
  if (inPhoneApp(location.pathname)) return;
  try {
    const { pins, layout } = readDock(localStorage.getItem(dockKey));
    const rooms = readRooms(localStorage.getItem(roomKey));
    return { pins, rows: Array.isArray(layout) ? layout : null, rooms };
  } catch { return undefined; }
}

export function useSharedDock(api: EngineApi) {
  const [store] = useState(() => {
    const listeners = new Set<() => void>();
    const controller = createDockSync({
      read: () => api.json<DockSnapshot>("/sidebar/dock"),
      write: (data) => api.json<DockSnapshot>("/sidebar/dock", { method: "POST", body: JSON.stringify(data) }),
    }, existingDock, () => listeners.forEach((notify) => notify()));
    return {
      ...controller,
      subscribe(notify: () => void) {
        listeners.add(notify);
        return () => { listeners.delete(notify); };
      },
    };
  });
  const view = useSyncExternalStore(store.subscribe, store.view);
  return { sync: store.sync, dock: view.local ? undefined : { ...view, edit: store.edit } };
}
