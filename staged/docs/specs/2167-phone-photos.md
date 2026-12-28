# Phone photos through PhoneLink

Issue: #2167<br>
Status: Implemented<br>
Owner: Web UI and PhoneLink maintainers<br>
Priority score: 6 | Blocks go-live: no

## Problem

Phone camera photos are often 3 to 8 MB. PhoneLink sends a whole message in
one request, with an 8 MiB body limit. Base64 image data is about one third
larger than the original file, so photos above roughly 6 MB can exceed that
limit and smaller camera photos take longer to upload. The exact frequency of
failed photo sends has not been measured.

## Goal and non-goals

Before attaching a photo in the phone app, reduce its dimensions or file size
when needed so it sends faster and fits the PhoneLink message limit. Preserve
its displayed orientation and keep small screenshots unchanged. Refuse a file
that is still over the limit without losing the draft text or other pictures.

This does not change computer-side attachment behavior, the message transport
limit, GIF animation, or the general file attachment flow.

## Value and priority

| Factor | Scale | Score | Why |
|---|---|---:|---|
| Value | 1–5 | 3 | Removes a real delay and failed-send case for phone photos. |
| Reach | 1–5 | 3 | PhoneLink users may attach photos regularly; frequency is unmeasured. |
| Confidence | 1–3 | 2 | The size limit and reported failure are known, but production frequency is unmeasured. |
| Effort | 1, 2, 3, 5, 8 | 2 | The change uses browser image APIs and the existing composer adapter. |
| Upkeep | 0–2 | 1 | Browser image decoding and canvas behavior need ongoing coverage. |

Priority score = 3 × 3 × 2 / (2 + 1) = 6.

## User experience

- In a PhoneLink session on a phone, choose a picture with the existing paperclip. The app processes it locally before adding it to the composer; the existing attachment loader remains visible while it is prepared.
- A picture no larger than 2048 px on its long side and 1 MB stays unchanged. Larger pictures are redrawn as JPEG at quality 0.85, with the long side capped at 2048 px and the source orientation applied. A GIF is kept unchanged.
- If preparation cannot decode an image, or the JPEG is not smaller, the original file is used. A resulting file above 6,000,000 bytes is refused. The message box shows the refusal above the pictures, and the draft text and other pictures remain.
- Desktop web UI pictures are attached unchanged. Chats and rooms use the same phone-aware attachment adapter.
- The transform adds no remote request or poll. It runs locally before the existing message upload; there is no additional response budget.
- The picker and attachment controls retain their existing keyboard, screen-reader and touch behavior. The refusal is exposed in the composer as an alert.

## Surfaces

- **Web UI:** The phone PhoneLink composer changes at phone widths, including 390 px. Desktop web UI behavior is unchanged. Chats and rooms share the behavior.
- **TUI:** N/A: picture attachments in this feature use the Web UI composer.
- **CLI and slash commands:** N/A: no command or CLI setting changes.
- **Desktop and mobile wrappers:** The PhoneLink phone web app applies the transform. The desktop wrapper and computer-side attachment handling are unchanged.
- **Agents and hub:** N/A: no agent, hub, or remote-computer behavior is added.
- **Engine routes and hook events:** N/A: attachments continue through the existing message contract; no route or hook is added.

## What people see

When an image is still too large after preparation, the composer shows:

> This picture is too large to send. Choose one under 6 MB.

The draft text and other attached pictures stay in place.

## Contract

- `inPhoneApp()` scopes processing to the phone app. The shared image attachment adapter runs `phonePhoto()` before adding a phone attachment; desktop files pass through unchanged.
- GIF files bypass redraw. Other images are decoded with their embedded orientation applied.
- Images at or below 2048 px on the long side and at or below 1,000,000 bytes pass through unchanged. Otherwise the image is redrawn as JPEG at quality 0.85, with a maximum long side of 2048 px. If decode fails or the JPEG is not smaller than the source, the source file is used.
- A file larger than 6,000,000 bytes after that process is rejected with the exact message above. A file of exactly 6,000,000 bytes is accepted.
- The existing attachment adapter and message payload remain the owners of chat and room uploads. No server or transport limit changes.

## Configuration

N/A: the dimensions, quality, and size threshold are fixed to fit the existing PhoneLink message limit and preserve small screenshots; no user setting is needed.

## Packaging

Core Web UI behavior. It uses `createImageBitmap`, canvas, and the existing attachment adapter; no package is added.

## Security and privacy

Image decoding and resizing happen in the phone browser before upload. No new service receives image data. The selected file, or its JPEG result, follows the existing PhoneLink attachment path to the paired computer.

## Scenarios

- If a phone user attaches a large camera photo that can be decoded, then the composer receives a smaller, correctly oriented JPEG when the redraw reduces its size.
- If a phone user attaches a small screenshot within the size and dimension limits, then the original file is preserved.
- If a phone user attaches a GIF, then its animation is preserved by sending the original file.
- If image decoding fails or redraw produces a file no smaller than the source, then the original is used and checked against the 6,000,000-byte limit.
- If a file remains over the limit, then it is refused and the existing draft text and other pictures remain.
- If the user attaches the same file on a computer, then it is sent unchanged.

## Failure modes

1. The browser cannot decode an image: use the original file and apply the size limit.
2. Canvas encoding returns no JPEG: use the original file and apply the size limit.
3. JPEG output is not smaller: use the original file and apply the size limit.
4. A GIF is above the size limit: preserve the original animation and refuse the file.
5. A transformed or original file exceeds 6,000,000 bytes: show the refusal and retain the draft and other attachments.
6. The attachment adapter runs on a computer: bypass phone processing and preserve the original file.

## Decisions

- Issue #2167 defines phone-only processing so existing computer behavior remains unchanged.
- Issue #2167 keeps GIFs unchanged to preserve animation and keeps small screenshots unchanged to preserve their sharpness.
- The 6,000,000-byte threshold leaves room for base64 expansion within the existing PhoneLink message limit; it is fixed rather than exposed as a setting.

## Build plan

- **Phone photo preparation (complete):** `phone-photo.ts` decodes, resizes, preserves orientation, and enforces the resulting file-size limit. It has no dependency on other lanes.
- **Composer integration and coverage (complete):** `image-attachment.ts` scopes preparation to the phone; the shared composer reports refusal while preserving the draft. Unit coverage and a 390 px browser proof cover the behavior. This lane depends on the preparation helper.

## Test plan

- `issue-2167-phone-photos.test.tsx`: large photo resized to at most 2048 px, rotation preserved, small screenshot unchanged, GIF unchanged, undecodable and still-too-large pictures handled, and computer uploads unchanged.
- Composer regression test: an oversized picture shows the refusal while the text and other pictures stay.
- `issue-2167-phone-photos.browser-proof.mjs`: verify a camera photo and small image at 390 px, refusal of an oversized GIF, preservation of the draft, and the sent message payload.
- Manual live proof after merge: send a 5 MB photo through PhoneLink on a real phone and time it. This has not yet been run.

## Measuring success

Record the source and resulting byte counts and dimensions in the browser proof, then measure elapsed upload time for a 5 MB camera photo on a real phone. Success means the photo arrives with its orientation intact in a few seconds and the unchanged small screenshot still looks sharp.

## Docs, site and changelog

- Repository docs: this spec and the PhoneLink feature page.
- In the app: N/A: no new help topic or setting is introduced.
- kollabor.ai: N/A: no site update is required for this composer behavior.
- The `changes/2167.changed.md` entry records the user-visible change.

## Open questions

None.
