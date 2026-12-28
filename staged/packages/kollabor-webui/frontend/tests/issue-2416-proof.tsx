import { useState } from "react";
import { createRoot } from "react-dom/client";
import type { EngineApi } from "../src/api";
import { GemAvatar } from "../src/components/gems/GemAvatar";
import { gemEngine } from "../src/components/gems/gem-engine";
import { GemAppearanceProvider } from "../src/components/gems/gem-appearance";

let portrait: Blob;
const api = {
  getGemAppearance: async () => ({}),
  saveGemHeadshot: async (_key: string, png: Blob) => { portrait = png; document.body.dataset.saved = "yes"; },
  getGemHeadshot: async () => portrait,
} as unknown as EngineApi;
function Proof() {
  const [fallback, setFallback] = useState(false);
  return <GemAppearanceProvider api={api}><main style={{ fontFamily: "sans-serif", padding: 32 }}>
    <h1>Gem portrait after a short visit</h1>
    {!fallback ? <GemAvatar key="live" gem="lapis" size={160} label="Live gem" /> : <GemAvatar key="fallback" gem="lapis" size={160} label="Saved portrait" />}
    <button onClick={() => { gemEngine.mount = () => false; setFallback(true); }}>Show saved portrait</button>
  </main></GemAppearanceProvider>;
}
createRoot(document.getElementById("root")!).render(<Proof />);
