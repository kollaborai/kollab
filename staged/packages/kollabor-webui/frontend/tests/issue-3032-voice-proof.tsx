import { createRoot } from "react-dom/client";
import type { EngineApi } from "@/api";
import { useRoomVoiceMode, VoiceRoomBar, VoiceRoomProvider } from "@/voice/voice-room";
import { Button } from "@/components/ui/button";
import { Microphone2Filled } from "@aliimam/icons";
import "@/styles.css";

const api = { json: async () => ({ state: "error", detail: "Voice is unavailable because livekit-server is not installed on the computer running Kollab. On macOS, install it with brew install livekit." }) } as unknown as EngineApi;
function Composer() {
  const voice = useRoomVoiceMode();
  return <main className="mx-auto mt-24 max-w-2xl space-y-3 p-4"><VoiceRoomBar /><div className="flex items-center justify-between rounded-lg border p-3"><span>Message the agent</span><Button size="icon" aria-label="Start voice" disabled={voice?.pending}><Microphone2Filled /></Button></div></main>;
}
createRoot(document.getElementById("root")!).render(<VoiceRoomProvider api={api} sessionId="proof"><Composer /></VoiceRoomProvider>);
