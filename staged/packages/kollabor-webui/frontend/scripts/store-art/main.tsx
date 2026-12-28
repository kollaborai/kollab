// Lays out one store picture: a headline, a phone with a photographed screen, and the agents around it.
// store-screenshots.mjs opens this page and calls window.show() for each picture.
import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import { GemAvatar, type GemAvatarProps } from "@/components/gems/GemAvatar";
import team from "../../../../../scripts/store_shots/team.json";
import "./art.css";

type Character = { who: string; size: number; x: number; sit?: number; up?: number; activity?: GemAvatarProps["activity"] };
type Picture = { headline: [string, string]; color: string; phone?: number; cast: Character[] };

const PHONE = 250; // the top of the phone, unless a picture moves it

function Gem({ who, size, x, sit, up, activity, phone }: Character & { phone: number }) {
  // An agent of the team wears its own look; any other keeps the one it is born with.
  const look = (who in team ? { hair: "none", fur: "none", ...team[who as keyof typeof team] } : {}) as Partial<GemAvatarProps>;
  const place = up === undefined ? { top: phone + (sit ?? 0) - size } : { bottom: up };
  return (
    <div className={up === undefined ? "gem" : "gem big"} style={{ left: x, width: size, height: size, ...place }}>
      {/* Drawn half again as large and scaled down: the engine draws at 2x and these pictures are 3x. */}
      <div style={{ transform: `scale(${2 / 3})`, transformOrigin: "0 0", width: size * 1.5, height: size * 1.5 }}>
        <GemAvatar {...look} gem={who} size={size * 1.5} season="none" motion="mood" activity={activity ?? "idle"} />
      </div>
    </div>
  );
}

function Art({ picture, screen, store }: { picture: Picture; screen: string; store: string }) {
  const phone = picture.phone ?? PHONE;
  return (
    <main className={store} style={{ background: picture.color }}>
      <h1>
        {picture.headline[0]}
        <br />
        {picture.headline[1]}
      </h1>
      {picture.cast.map((one) => (
        <Gem key={one.who} {...one} phone={phone} />
      ))}
      <div className="phone" style={{ top: phone }}>
        <img src={screen} alt="" />
        <div className="status">
          <span>9:41</span>
          <i />
          <svg viewBox="0 0 72 13" width="72" height="13" fill="none" stroke="#fff" strokeLinecap="round">
            <path strokeWidth="3" d="M2 9v2M7 7v4M12 4v7M17 2v9" />
            <path strokeWidth="2" d="M25 5a10 10 0 0 1 14 0M28 8a6 6 0 0 1 8 0M32 11h0" />
            <rect x="47" y="1" width="21" height="11" rx="4" strokeOpacity="0.5" />
            <path strokeWidth="7" strokeLinecap="butt" d="M49 6.5h17" />
            <path strokeWidth="2" strokeOpacity="0.5" d="M71 5v3" />
          </svg>
        </div>
      </div>
    </main>
  );
}

const root = createRoot(document.getElementById("root")!);
Object.assign(window, {
  show: async (picture: Picture, screen: string, store: string) => {
    flushSync(() => root.render(<Art key={picture.headline[0] + store} picture={picture} screen={screen} store={store} />));
    await document.querySelector<HTMLImageElement>(".phone img")!.decode();
  },
});
