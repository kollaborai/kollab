// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { useRoomVoiceMode, VoiceRoomBar, VoiceRoomProvider } from "@/voice/voice-room";

it("disables voice and shows recovery until the server is ready", async () => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  const json = vi.fn().mockResolvedValueOnce({ state: "error", detail: "Install livekit-server: brew install livekit" })
    .mockResolvedValue({ state: "ready", detail: "ready" });
  function Probe() {
    const mode = useRoomVoiceMode();
    return <><button disabled={mode?.pending}>Start voice</button><VoiceRoomBar /></>;
  }
  const element = document.createElement("div");
  document.body.append(element);
  const root = createRoot(element);
  await act(async () => root.render(<VoiceRoomProvider api={{ json } as unknown as EngineApi} sessionId="s"><Probe /></VoiceRoomProvider>));
  expect(element.querySelector("button")?.disabled).toBe(true);
  expect(element.textContent).toContain("brew install livekit");
  const retry = [...element.querySelectorAll("button")].find((button) => button.textContent === "Check again");
  expect(retry).toBeDefined();
  await act(async () => retry?.click());
  expect(element.querySelector("button")?.disabled).toBe(false);
  await act(async () => root.unmount());
  element.remove();
});
