// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { VoiceModeProvider, useVoiceMode, type VoiceMode } from "@/voice-mode";

let latest: VoiceMode;
function Probe() { latest = useVoiceMode(); return null; }
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

it("polls lightweight voice state, pauses when hidden, and backs off without clearing activity", async () => {
  vi.useFakeTimers();
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  let hidden = false;
  vi.spyOn(document, "hidden", "get").mockImplementation(() => hidden);
  const getVoiceState = vi.fn().mockResolvedValue({ voice_requested: true, voice_activity: { stage: "listening" } });
  const getSessionState = vi.fn().mockResolvedValue({ system: { voice_requested: true, voice_activity: { stage: "listening" } } });
  const api = { getVoiceState, getSessionState } as unknown as EngineApi;
  const store = { inputs: {}, subscribe: () => () => {} };
  const container = document.createElement("div");
  const root = createRoot(container);
  await act(async () => { root.render(createElement(VoiceModeProvider, { api, sessionId: "s", running: false, store, sendCommand: () => {} }, createElement(Probe))); });
  expect(getSessionState).not.toHaveBeenCalled();
  expect(latest.activity?.stage).toBe("listening");
  hidden = true;
  await act(async () => { document.dispatchEvent(new Event("visibilitychange")); await vi.advanceTimersByTimeAsync(3000); });
  const count = getVoiceState.mock.calls.length;
  await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
  expect(getVoiceState).toHaveBeenCalledTimes(count);
  getVoiceState.mockRejectedValueOnce(new Error("offline"));
  hidden = false;
  await act(async () => { document.dispatchEvent(new Event("visibilitychange")); });
  expect(latest.activity?.stage).toBe("listening");
  const afterError = getVoiceState.mock.calls.length;
  await act(async () => { await vi.advanceTimersByTimeAsync(600); });
  expect(getVoiceState).toHaveBeenCalledTimes(afterError);
  await act(async () => { await vi.advanceTimersByTimeAsync(600); });
  expect(getVoiceState).toHaveBeenCalledTimes(afterError + 1);
  await act(async () => root.unmount());
});
