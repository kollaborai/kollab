# Issue 2410: light hat gallery capture

## Setup

From `packages/kollabor-webui/frontend`, install the frontend dependencies with `npm ci` when they are not installed, then start the local frontend:

```sh
npm run dev -- --host 127.0.0.1 --port 4173
```

The `gem-lab.html` development page renders the hat gallery from the built-in hat list.

## Browser scenario

1. Open `http://127.0.0.1:4173/gem-lab.html?view=hats` in Chromium.
2. Select **Light**.
3. Wait until the gallery canvases finish rendering. Check the gallery includes Bunny Ears, Glitter Tiara, Liberty Crown, Sailor, Chef, Propeller, and Santa.
4. Open Chromium DevTools, run **Capture full size screenshot**, and save the image as `hats-light.png`.

## Pass condition

The full-page image shows all seven named hats on the light page. Pale ears, tiara details, crown rays, sailor cap, chef lobes, both propeller blades, and Santa trim have visible edges against the light background.
