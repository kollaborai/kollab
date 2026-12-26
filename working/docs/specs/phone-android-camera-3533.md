# Take a photo from an Android chat

Issue: #3533
Status: Implemented
Owner: Mobile and Web UI
Priority score: 6 | Blocks go-live: no

## Problem
The Android app's paperclip opens the system photo picker, which has no camera
action. Someone who wants to share a new photo has to leave the chat, take it,
then return. Issue #3533 reproduces this on an Android 14 emulator. The iPhone
picker already includes a camera.

## Goal and non-goals
Let someone take a photo from the Android app's chat composer and attach it in
the same way as a picked image. Keep the existing attachment picker behavior in
browsers and on iPhone. This does not add a separate camera screen, change how
chat images are sent, or change the rest of the composer.

## Value and priority
| Factor | Scale | Score | Why |
|---|---|---|---|
| Value | 1–5 | 3 | Removes the need to leave a chat to capture a photo. |
| Reach | 1–5 | 2 | Applies to Android app users attaching new photos. |
| Confidence | 1–3 | 3 | The picker behavior was reproduced on an Android emulator. |
| Effort | 1–8 | 2 | Uses the existing composer and Android WebView file-input flow. |
| Upkeep | 0–2 | 1 | Android camera and WebView behavior need occasional maintenance. |

Priority = 3 × 2 × 3 / (2 + 1) = 6.

## User experience
In the Android app, tapping the paperclip opens **Photo Library** and **Take
Photo**. Photo Library uses the existing system picker. Take Photo opens the
phone's rear camera. After a successful capture, the photo appears above the
message box as an ordinary image attachment. Canceling capture adds no image.
The user can remove the image before sending.

The image remove icon stays compact on touch screens while its hit area remains
at least 44 px. On iPhone and in browsers, the paperclip continues to open the
platform's existing picker.

This flow uses local system UI and adds no PhoneLink or engine requests. Sending
the image follows the existing chat attachment flow. Existing labels and
controls remain accessible, and the two menu items have 44 px minimum height.

## Surfaces
- Web UI at 1280, 820 and 390 px: only the Android store app gets the two-item
  menu; other browser builds keep the existing picker. The compact remove icon
  keeps a touch-sized hit area.
- TUI, CLI flags, slash commands and pipe mode: N/A; this is a chat composer
  interaction.
- Desktop app and phone wrappers: the Android wrapper supports camera capture.
  iPhone and desktop keep their existing picker behavior.
- Agents and hub: N/A; this is a local composer attachment action.
- Engine routes and hook events: N/A; capture adds no route or event.

## What people see
The Android app menu items are **Photo Library** and **Take Photo**. A captured
photo appears in the existing attachment preview above the message box.

## Contract
The web UI shows the menu only in the store build when the detected platform is
Android. Photo Library uses the existing composer attachment input. Take Photo
creates a hidden file input with `accept="image/*"` and
`capture="environment"`; a returned file is added to the composer, and a
canceled input is removed without adding an attachment.

The Android manifest declares the image-capture intent query so Android package
visibility lets the WebView find the camera app. `MainActivity` clears its
app-specific Pictures directory at startup; the chat attachment has its own
copy. The remove control keeps its compact visual size and has a touch target of
at least 44 px.

## Configuration
N/A: the camera action is a fixed composer behavior, with no user setting.

## Packaging
The feature belongs to the web composer and the Android store app wrapper. It
uses the existing file input, WebView and attachment handling; no new package is
needed.

## Security and privacy
Capture is handed to the phone's system camera through the existing file-input
flow. The Android wrapper uses app-specific storage for the WebView's camera
output and clears that temporary folder when the app starts. The image follows
the existing chat attachment path when the user sends it. No new permission or
privacy-policy change is required for this feature.

## Scenarios
- If someone taps the paperclip in the Android app, then Photo Library and Take
  Photo are available.
- If someone takes a photo and accepts it, then it appears as a normal composer
  attachment.
- If someone cancels capture, then the composer receives no new attachment.
- If someone taps the paperclip in a browser or on iPhone, then the existing
  platform picker opens.
- If someone removes a picture on a touch screen, then the icon remains compact
  and the control remains reachable with a finger.

## Failure modes
- Camera capture is canceled or returns no file: no attachment is added.
- The camera cannot be opened: no camera result reaches the composer; the
  existing picker remains available through Photo Library.
- The photo library picker is canceled: no attachment is added.
- The Android app restarts: temporary camera files from the prior start are
  cleared; images already attached to a chat use the chat's own copy.
- The user removes a captured photo before sending: it is removed from the
  composer like any other image attachment.

## Decisions
The existing WebView file-input handling is used for capture, with the
`environment` capture hint for the rear camera. The Android manifest declares
the camera intent query for package visibility. Camera output is temporary in
the app-specific Pictures folder and is cleared at startup; chat attachments
remain managed by the existing composer.

## Build plan
Implemented across the assistant UI attachment control and Android wrapper. The
frontend owns the menu and attachment insertion; the wrapper owns Android
camera visibility and cleanup.

## Test plan
`packages/kollabor-webui/frontend/tests/issue-3533-android-photo.test.tsx`
covers the Android app menu and unchanged picker behavior on other platforms.
`tests/unit/test_issue_3533_android_photo.py` checks the camera intent query and
temporary photo cleanup. The browser proof covers 390 px and 820 px. The
Android emulator check confirms capture returns a photo to the composer and
canceling adds nothing.

## Measuring success
The frontend and Android regression tests pass, and an Android app capture
appears in the composer as a normal image attachment. Canceling capture leaves
the attachment list unchanged.

## Docs, site and changelog
The feature is covered by the issue's added and fixed changelog fragments. No
separate site or in-app help update is needed for the focused composer action.

## Open questions
None.
