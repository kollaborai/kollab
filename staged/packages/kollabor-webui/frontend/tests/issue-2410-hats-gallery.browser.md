# Issue 2410: light hat gallery capture

## Run the browser proof

From `packages/kollabor-webui/frontend`, install the frontend dependencies with `npm ci` when they are not installed, then run:

```sh
npm run test:e2e:issue-2410-hats -- ./hat-proof
```

The script builds the standalone Gem Lab entry, opens it in Chromium, selects **Light**, verifies the seven named hats have rendered canvases, and saves `hat-proof/hats-light.png`. It runs on the registered CI browser suite too; CI stores the screenshot with the browser acceptance artifacts.

## Pass condition

The full-page image shows all seven named hats on the light page. Pale ears, tiara details, crown rays, sailor cap, chef lobes, both propeller blades, and Santa trim have visible edges against the light background.
