# Store screenshot plan

Use the `kollab-product-shots` demo stack and a sanitized review/demo computer.
Never show a private project, account, credential, host name, relay code, or
personal notification. Capture the final store build after the #2148 demo flow
is available.

## Device support recommendation

Ship **iPhone-only for v1**. The phone UI is the intended controller surface;
an iPad listing would require a separate layout and review pass. This lane sets
`TARGETED_DEVICE_FAMILY` to `1` in the XcodeGen project and generated Xcode
project. Revisit iPad support only after the app has an intentional tablet
layout and tablet screenshots. Therefore no iPad 13-inch screenshot is needed
for this release. If iPad is enabled later, prepare 13-inch portrait images at
2064 × 2752 or 2048 × 2732.

## Apple App Store screenshots

Use portrait unless a screen reads much better in landscape. Apple currently
accepts these large iPhone display sizes:

| Device display class | Portrait size to capture | Notes |
|---|---:|---|
| iPhone 6.9-inch | 1320 × 2868 px | Current largest iPhone class; use for the primary set. |
| iPhone 6.5-inch | 1284 × 2778 px | Alternate accepted 6.5-inch size: 1242 × 2688 px. |
| iPad 13-inch, if enabled | 2064 × 2752 px or 2048 × 2732 px | Not needed for the recommended iPhone-only v1. |

Apple submission can use one qualifying iPhone size; prepare a matching set for
both 6.9-inch and 6.5-inch classes for broad compatibility. See Apple's
[screenshot specifications](https://developer.apple.com/help/app-store-connect/reference/app-information/screenshot-specifications).

## Google Play assets

- **Phone screenshots:** 2–8 images, PNG or JPEG, each side 320–3840 px, up to
  8 MB per image. Use portrait 9:16 images for a consistent set.
- **Feature graphic:** 1024 × 500 px, JPEG or 24-bit PNG with no alpha channel.
- **Capture set:** use the same safe phone screens as the Apple listing. See
  [Google Play preview asset requirements](https://support.google.com/googleplay/android-developer/answer/9866151?hl=en).

## Screens to capture

1. **Try the Demo start/connected state:** show a clear route into the demo and
   its connected status without exposing a reusable pairing secret.
2. **Agent conversation:** a short, polished coding/planning exchange with
   synthetic project details and no personal or provider data.
3. **Terminal:** a safe sample command and output in a fictional workspace.
4. **Project files:** a sanitized tree or file preview that demonstrates
   computer-side project access.
5. **Voice or session control:** include only if the final demo can show it
   reliably and the UI is legible in the screenshot.

Do not include the real App Review pairing code in store screenshots.

## Captured set

The images in [`screenshots/`](screenshots/) come from the store build's demo
mode, so they hold only the sample workspace. Each size has the same four
screens, in upload order: chat, terminal, files, start.

| Store slot | Files | Pixels |
|---|---|---:|
| App Store iPhone 6.9-inch | `iphone-6.9-*.png` | 1320 × 2868 |
| App Store iPhone 6.5-inch | `iphone-6.5-*.png` | 1284 × 2778 |
| Google Play phone | `play-phone-*.png` | 1080 × 1920 |

Re-shoot them after a visible change to the phone app:

```bash
cd packages/kollabor-webui/frontend
KOLLAB_STORE_BUILD=1 npm run build:store
node scripts/store-screenshots.mjs ../../../docs/store/screenshots
```

The script pins the page clock to a date with no seasonal gem hat, so the
images do not date. The Play feature graphic (1024 × 500) is not made yet.
