import { createRoot } from "react-dom/client";
import { GemAvatar } from "@/components/gems/GemAvatar";

createRoot(document.querySelector("#top-hat-avatar")!).render(
  <GemAvatar
    gem="lapis"
    caste="communication"
    color={[30, 90, 180]}
    size={180}
    live
    activity="idle"
    face="pill"
    season="none"
    hat="top"
    hair="none"
    fur="none"
  />,
);

window.setTimeout(() => {
  document.documentElement.dataset.topHatFixture = "ready";
}, 2500);
