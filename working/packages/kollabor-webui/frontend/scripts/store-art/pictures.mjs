// The store pictures in upload order. `photo` names a screen that store-screenshots.mjs photographs.
// The cast is drawn on a picture 440 wide: `size` and `x` of each agent's box, and `sit`, how far its box reaches
// below the top of the phone, or `up`, how far it stays above the bottom of the picture.
export const PICTURES = [
  {
    photo: "chat",
    headline: ["Your AI agents", "in your pocket"],
    color: "#78be21",
    cast: [
      { who: "lapis", size: 122, x: 34, sit: 10, activity: "dance" },
      { who: "citrine", size: 122, x: 160, sit: 2 },
      { who: "coral", size: 122, x: 288, sit: 14, activity: "dance" },
    ],
  },
  {
    photo: "team",
    headline: ["See who is", "working on what"],
    color: "#ffcb2e",
    cast: [
      { who: "coral", size: 116, x: 48, sit: 13, activity: "thinking" },
      { who: "lapis", size: 116, x: 166, sit: 9 },
      { who: "amethyst", size: 116, x: 284, sit: 9 },
      { who: "ruby", size: 214, x: 234, up: 30, activity: "messaging" },
    ],
  },
  {
    photo: "live",
    headline: ["Say yes and", "it goes live"],
    color: "#ff7a59",
    cast: [
      { who: "lapis", size: 118, x: 40, sit: 9, activity: "dance" },
      { who: "koordinator", size: 122, x: 160, sit: 6, activity: "dance" },
      { who: "amethyst", size: 118, x: 288, sit: 9, activity: "dance" },
    ],
  },
  {
    photo: "git",
    headline: ["Check every", "change"],
    color: "#4db5ff",
    cast: [
      { who: "ruby", size: 112, x: 54, sit: 9 },
      { who: "citrine", size: 116, x: 164, sit: 2 },
      { who: "coral", size: 116, x: 282, sit: 13 },
      { who: "koordinator", size: 230, x: 212, up: 26, activity: "searching" },
    ],
  },
  {
    photo: "terminal",
    headline: ["Your terminal", "on your phone"],
    color: "#ff9cc8",
    cast: [
      { who: "amethyst", size: 116, x: 48, sit: 9 },
      { who: "koordinator", size: 118, x: 162, sit: 6 },
      { who: "lapis", size: 116, x: 282, sit: 9 },
      { who: "citrine", size: 230, x: 222, up: 26, activity: "tasking" },
    ],
  },
  {
    photo: "look",
    headline: ["Give every", "agent a face"],
    color: "#f6ecd9",
    phone: 352,
    cast: [
      { who: "moonstone", size: 104, x: 8, sit: -76 },
      { who: "nephrite", size: 104, x: 116, sit: -80 },
      { who: "pearl", size: 104, x: 220, sit: -76 },
      { who: "spinel", size: 108, x: 324, sit: -76 },
      { who: "sapphire", size: 112, x: 34, sit: 12 },
      { who: "citrine", size: 112, x: 136, sit: 2 },
      { who: "ruby", size: 108, x: 234, sit: 8 },
      { who: "jasper", size: 112, x: 326, sit: 20 },
    ],
  },
];

// Google Play's banner, which it calls the feature graphic. It is 1024 x 500, laid out at that size.
export const BANNER = {
  photo: "chat",
  headline: ["Your AI agents", "in your pocket"],
  color: "#78be21",
  phone: 196,
  cast: [
    { who: "lapis", size: 128, x: 624, sit: 10, activity: "dance" },
    { who: "citrine", size: 128, x: 750, sit: 2 },
    { who: "coral", size: 128, x: 878, sit: 15, activity: "dance" },
  ],
};
