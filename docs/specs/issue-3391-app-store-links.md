# Links to the phone app in the App Store

Issue: #3391 and #3392  
Status: Implemented, waits for the app to be live  
Owner: Mobile and Web UI  
Priority score: 27 | Blocks go-live: no, it follows the go-live

## Problem
Once the phone app is in the App Store, two places in Kollab do not say so. **Settings > PhoneLink** tells people that they need no app, and **Update Kollab** in an outdated phone app opens the support page instead of the page where the update is. The first was seen on screen, the second in the code. How many people it reaches is not measured.

## Goal and non-goals
Someone with an iPhone finds the app from the computer's PhoneLink page, and gets to the update with one tap. A link to Google Play is no part of this, because the app is not live there. Pairing in the phone's browser stays as it is.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1 to 5 | 3 | Without it nobody learns from Kollab that the app exists. |
| Reach | 1 to 5 | 3 | Everybody who pairs an iPhone, and each update. |
| Confidence | 1 to 3 | 3 | Both places were read and tried. |
| Effort | 1 to 8 | 1 | One address in two places. |
| Upkeep | 0 to 2 | 0 | The address of an App Store page does not change. |

Priority score = 3 x 3 x 3 / (1 + 0) = 27.

## User experience
- On the computer, the first step of **Settings > PhoneLink** has one more sentence with the link. It opens in a new tab.
- In the phone app, **Update Kollab** opens the App Store page on an iPhone. The phone switches to its App Store app by itself.
- Nothing loads for it and nothing polls: the address is in the code. PhoneLink requests: none.
- The link is an ordinary link with its own words, so a keyboard and a screen reader reach it.

## Surfaces
- Web UI at 1280, 820 and 390 px: the new sentence.
- Phone app and phone page over PhoneLink: they do not show the sentence, because the person already uses the phone there.
- TUI, CLI flags, slash commands, pipe mode: N/A, PhoneLink is set up in the web UI.
- Desktop app: shows the web UI, so it has the sentence too.
- Agents and the hub, engine routes, hook events: N/A, nothing there changes.

## What people see
- **On an iPhone you can use the app instead. Get Kollab AI in the App Store, tap Pair a Computer and scan the code there.** The words "Kollab AI in the App Store" are the link.
- "No extra app to install." is gone.
- **Update Kollab** keeps its label.

## Contract
`APP_STORE_URL` in `packages/kollabor-webui/frontend/src/phonelink/version-gate.ts` is the only place with the address. `PhoneLinkPanel.tsx` uses it for the link, and the update button uses it on iOS. Android and the browser keep the addresses they had.

## Configuration
N/A: the address of the app is the same for everybody.

## Packaging
Core, in the web UI package. It is a sentence and an address.

## Security and privacy
The link goes to `apps.apple.com` and carries nothing about the person or the computer. It is only followed when the person taps it, and it is opened with `noreferrer`.

## Scenarios
- If a person opens **Settings > PhoneLink** on a computer, then the sentence with the link is there.
- If a person opens the same page in the phone app, then the sentence is not there.
- If an iPhone app is too old for its computer, then **Update Kollab** opens the App Store page.
- If an Android app is too old for its computer, then **Update Kollab** goes where it went before.

## Failure modes
- The app is not live yet: the link shows an error page of Apple. For this reason the change is merged only after Apple's public lookup answers with one result.
- The app is taken out of the store: the same page shows. The address has to be taken out again.
- The computer is offline: the link does not open. Pairing needs the network as well.
- The app is not offered in the person's country: Apple says so on its page. Pairing in the browser still works.
- Someone reads the sentence on an Android phone's browser: it names the iPhone, so it does not mislead.

## Decisions
- One address without a country, so Apple shows the page of the person's own store. Decided in this pull request.
- No picture and no store badge: the page is about pairing, and the sentence is enough. Decided in this pull request.

## Build plan
One lane: `version-gate.ts`, `PhoneLinkPanel.tsx` and their tests.

## Test plan
`tests/issue-3391-store-links.test.tsx` checks the link on the computer's page, that the phone app does not show it, and where **Update Kollab** goes on an iPhone. `tests/phonelink-panel-shots.mjs` takes pictures at 390, 820 and 1280 px. By hand after the go-live: tap both links on an iPhone.

## Measuring success
Both links open the page of the app on an iPhone. How many people follow them is not counted.

## Docs, site and changelog
`changes/3391.added.md` and `changes/3392.fixed.md`. The site gets its own link to the app in its own pull request.

## Open questions
None.
