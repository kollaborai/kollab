# Store pictures

Six pictures sell the app on both stores, and Google Play adds a banner. Each one shows a real phone screen with a
team of agents at work, a short headline and the agents' characters. One command makes all of them:

```bash
python scripts/store_shots/run.py
```

Run it again after a visible change to the phone app, look at every picture, and upload the new ones. It takes about
three minutes and saves over [`screenshots/`](screenshots/).

It needs a Mac (for the iPhone's font), Google Chrome, and the web UI's packages (`npm ci` in
`packages/kollabor-webui/frontend`).

## The pictures

In upload order:

| File | Headline | Screen |
|---|---|---|
| `1-chat` | Your AI agents in your pocket | A photo of a sketch goes in and the team builds the page |
| `2-team` | See who is working on what | The agent list with agents at work |
| `3-live` | Say yes and it goes live | The end of the same chat |
| `4-git` | Check every change | The change that the team made |
| `5-terminal` | Your terminal on your phone | The checks and the publish command |
| `6-look` | Give every agent a face | An agent's Appearance page |

| Store slot | Files | Pixels |
|---|---|---:|
| App Store, iPhone with Dynamic Island (medium display) | `app-store-*.png` | 1206 × 2622 |
| Google Play, phone | `google-play-1-*.png` to `google-play-6-*.png` | 1080 × 1920 |
| Google Play, feature graphic | `google-play-banner.png` | 1024 × 500 |

Apple requires that one iPhone size and scales it for the others. The app is iPhone-only, so there are no iPad
pictures. The banner shows the first picture's headline, phone screen and characters.

## How it works

1. `scripts/store_shots/run.py` starts a throwaway Kollab: its own home folder, free ports, and six agents that work on
   the website of a bakery (`scripts/store_shots/bakery/`). A script answers as their model, so the story is the same
   every time. The agents, their messages, the file changes and the terminal are real.
2. `packages/kollabor-webui/frontend/scripts/store-screenshots.mjs` opens the web UI in Chrome at an iPhone's size, with
   the iPhone's room for the clock and the home bar. The phone app shows the same screens. It plays the story and
   photographs each screen.
3. `scripts/store-art/` in the same folder lays each photo out: headline, color, phone frame, clock row and characters.
   Change the headlines, the colors and the cast in `pictures.mjs`. The agents' looks are in
   `scripts/store_shots/team.json`.
4. It stops everything it started and removes the throwaway home folder.

To work on the pictures, start it with `--keep`. It leaves the team running and prints the command that takes all the
pictures again. Press Control-C to stop.

## Rules

- No picture shows the demo, a sign-in page or a start screen. Apple asks for the app in use
  ([guideline 2.3.3](https://developer.apple.com/app-store/review/guidelines/#accurate-metadata)).
- No real project, account, computer name or person, and no other company's name or logo. The tool stops when a screen
  holds the word "demo", a private folder, or the name of your computer or user.
- Every headline is true of the app that is in the store.
- Never show a pairing code or the App Review link.

Sizes come from Apple's [screenshot specifications](https://developer.apple.com/help/app-store-connect/reference/app-information/screenshot-specifications)
and Google Play's [preview asset requirements](https://support.google.com/googleplay/android-developer/answer/9866151?hl=en).
