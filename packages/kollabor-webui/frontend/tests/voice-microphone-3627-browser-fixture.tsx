import { createElement, useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import { VoiceButtons } from "../src/voice/voice-buttons";
import type { Microphone } from "../src/voice/microphone";

declare global {
  interface Window {
    __voiceMicrophone3627Proof?: {
      setLook: (look: Microphone["look"]) => void;
    };
  }
}

function ComposerProof() {
  const [look, setLook] = useState<Microphone["look"]>("off");
  const microphone = useMemo<Microphone>(() => ({
    look,
    share: look === "starting" ? 0.42 : null,
    talking: look === "on",
    press: look === "starting" ? null : {
      does: look === "off" ? "talk" : look === "on" ? "mute" : "unmute",
      run: () => setLook(look === "off" ? "starting" : look === "on" ? "muted" : "on"),
    },
    turnOff: look === "off" ? null : () => setLook("off"),
    level: () => 0.76,
    about: "Talk instead of typing. The first time, Kollab sets voice up for you.",
  }), [look]);

  useEffect(() => {
    window.__voiceMicrophone3627Proof = { setLook };
    return () => { delete window.__voiceMicrophone3627Proof; };
  }, []);

  return createElement(
    "main",
    { className: "min-h-screen bg-background px-5 pb-8 pt-12 text-foreground" },
    createElement(
      "div",
      { className: "mx-auto flex w-full max-w-3xl items-end", style: { minHeight: "calc(100vh - 5rem)" } },
      createElement(
        "div",
        {
          "data-slot": "aui_composer-shell",
          "data-voice-look": look,
          className: "flex w-full min-w-0 flex-1 flex-col gap-2 rounded-(--composer-radius) bg-(--composer-bg) p-(--composer-padding) shadow-[0_4px_16px_-8px_rgba(0,0,0,0.08),0_1px_2px_rgba(0,0,0,0.04)] dark:shadow-none",
        },
        createElement(
          "div",
          { className: "aui-composer-row flex flex-wrap items-end gap-1.5" },
          createElement("textarea", {
            "aria-label": "Message input",
            placeholder: "Message…",
            rows: 1,
            className: "aui-composer-input caret-primary placeholder:truncate placeholder:text-muted-foreground/80 max-h-32 min-h-9 min-w-0 flex-1 resize-none bg-transparent px-1 py-1.5 text-base leading-6 pointer-coarse:min-h-11 pointer-coarse:py-2.5 outline-none pointer-fine:text-sm",
          }),
          createElement(
            "div",
            { className: "aui-composer-slot relative ml-auto flex shrink-0 items-center gap-1.5" },
            createElement(VoiceButtons, { microphone }),
          ),
        ),
      ),
    ),
  );
}

const root = document.getElementById("root");
if (!root) throw new Error("Voice microphone proof root is missing.");
createRoot(root).render(createElement(ComposerProof));
