# The iPhone's camera opens a pairing code in the app

Issue: #3515  
Status: Implemented, waits for two steps of the owner  
Owner: Mobile  
Priority score: 2 | Blocks go-live: no

## Problem
A person who has the app and scans the pairing code with the iPhone's own camera lands on a web page. To pair the app they have to know that the scanner is inside the app. The app registers no web address with iOS, so iOS opens the browser. How often it happens is not measured.

## Goal and non-goals
Scanning the code with the phone's camera opens it in the app, with the same checks as a scan inside the app. Android is no part of this: its file on the website needs the fingerprint of the key that Google Play signs with, and that key does not exist yet. Codes of a self-hosted relay stay with the browser.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1 to 5 | 3 | The camera is what most people try first. |
| Reach | 1 to 5 | 1 | Once for each phone. |
| Confidence | 1 to 3 | 2 | It follows from how iOS opens links; the camera with a signed app is not tried yet. |
| Effort | 1 to 8 | 2 | A right of the app, a hand-over to the page and one dialog. |
| Upkeep | 0 to 2 | 1 | The file on the website and the right of the app id have to stay. |

Priority score = 3 x 1 x 2 / (2 + 1) = 2.

## User experience
- Before: camera, web page, open the app, **Scan QR Code**, scan again. After: camera, app, the usual checks.
- The link goes the same way as a scanned code: **Where Your Messages Go**, then the fingerprint, then the approval on the computer.
- Nothing extra loads and nothing polls. PhoneLink requests: the same ones as for a scan in the app.
- The dialog has two buttons that a finger, a keyboard and a screen reader reach.

## Surfaces
- iOS app: opens links of `kollabor.ai` that are pairing links.
- Web UI at 1280 and 820 px: N/A. The dialog exists only in the packaged phone app, at 390 and 820 px.
- Android app and desktop app: no change.
- TUI, CLI flags, slash commands, pipe mode, agents and the hub: N/A, pairing a phone is no part of them.
- Engine routes and hook events: N/A, the link is handled in the phone app.

## What people see
On a phone that is already paired: **This Phone Is Already Paired**, "It stays paired with its computer. To pair it with another one, open Settings, then Computers, and choose Unpair This Phone.", with **Close** and **Open Computers**.

## Contract
- `kollab-desktop_iOS.entitlements` and `project.yml` hold the right for links of `kollabor.ai`.
- `desktop/src-tauri/src/lib.rs` takes the opened link, `phone_nav.rs` lets only a secure address through. The link waits in the page's session storage under `kollab.phone.opened-link`, and the event `kollab:opened-link` announces it.
- `desktop/mobile/app.js` takes the link when it starts and at each event, and checks it with the same `parseInvite` as a scanned code.
- `src/phonelink/KeptLinkDialog.tsx` is the dialog.

## Configuration
N/A: there is nothing to choose. The address of the website is fixed, because Apple ties the right to it.

## Packaging
Core of the phone app. A plugin can not open links for an app.

## Security and privacy
- A link from outside is treated like a scanned code: it pairs nothing by itself. The person still compares the fingerprint, and the computer still has to approve the phone.
- A paired phone keeps its computer, so a foreign link can not move it to another one.
- An address that is no pairing link is dropped. Kollab does not write the link to a log.
- Nothing new leaves the phone, and the relay sees the same as before.

## Scenarios
- If the app is closed and the person scans the code with the camera, then the app starts and opens the code.
- If the app is open, then the same happens on its start page.
- If a scan is running in the app, then it stops and the link opens.
- If the sample workspace is open, then it closes and the link opens.
- If the phone is already paired, then the dialog shows and the pairing stays.
- If the person has not agreed to **Where Your Messages Go**, then this page comes first, and **Not Now** drops the link.
- If the app is not installed, then the link opens in the browser as before.

## Failure modes
- The code is older than about five minutes: the app says **This QR code has expired. Create a new one on your computer.** and offers to scan the new one.
- The link is no pairing link: it is dropped, and the app stays where it was.
- The page has not loaded when the link comes in: the link waits in the session storage and is taken at the start.
- The file on the website is missing or wrong: iOS opens the browser, as today.
- The app id does not have the right: a store build can not be signed. For this reason the pull request waits.

## Decisions
- A paired phone keeps its computer and says so, instead of asking whether to change it. Decided in this pull request, because unpairing deletes data on the phone.
- Codes of a self-hosted relay are not opened, because Apple's right names one website. Decided in this pull request.

## Build plan
One lane for the app (`desktop/`, `KeptLinkDialog.tsx`). The file on the website is in a pull request of the site. The owner switches on Associated Domains for the app id.

## Test plan
`tests/issue-3515-opened-link.test.mjs` for the start page, a test in `phone_nav.rs` for the address, `tests/phonelink-store-opened-link-3515-browser-proof.mjs` for the whole way at 390 and 820 px. Tried on the iPhone simulator with a link handed over the way iOS does it. By hand when both steps of the owner are done: the camera with a signed app.

## Measuring success
A code scanned with the camera of an iPhone that has the app is paired without a second scan. It is tried once with the first signed build.

## Docs, site and changelog
`docs/features/phone-access.md`, `changes/3515.added.md`, and the file for Apple on the website.

## Open questions
None.
