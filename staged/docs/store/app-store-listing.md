# App Store listing draft

## Metadata

| Field | Draft | Character count / limit |
|---|---|---:|
| Name | `Kollab AI` | 9 / 30 |
| Subtitle | `Your agents, from your iPhone` | 29 / 30 |
| Promotional text | `Control the AI agents running on your own computer from your iPhone.` | 68 / 170 |
| Keywords | `coding,terminal,assistant,computer,remote,voice,automation,programming,workflow,pairing` | 87 / 100 |
| Description | See below | 1,304 / 4,000 |
| Primary category | Developer Tools | — |
| Privacy policy | https://kollabor.ai/privacy | — |
| Support | https://kollabor.ai/support | — |

The App Store Connect record is named `Kollab AI`: App Store Connect refused
plain `Kollab` because another app already uses that name.

Apple allows a 30-character name and subtitle, 170-character promotional
text, and 100 characters of comma-separated keywords. This keyword set avoids
the app name, subtitle words, and selected category. See Apple's current
[product page metadata guidance](https://developer.apple.com/app-store/product-page/).

Store copy is a launch draft. Confirm that the `Try the Demo` flow from #2148
is present before publishing references to the demo.

## Description

Kollab puts your own computer-based AI agents at your fingertips.

Pair your iPhone with Kollab running on your computer. Then chat with your
agents, review work, open terminals and files, and continue a task while away
from your desk.

Your computer does the work. Agents, tools, project files, provider accounts,
and credentials stay on the computer. Kollab for iPhone is a controller for
that computer, not a remote desktop.

Pair privately

• Scan a one-time QR code from your computer and approve the phone there.
• Each phone gets its own link. Revoke it from the computer at any time.
• PhoneLink encrypts app requests end to end between your phone and computer;
  TLS protects network traffic, and the relay cannot read the payloads.

Work from anywhere

• Talk with the agents configured on your computer.
• Follow responses and review project context.
• Use the terminal, files, and voice features supported by the connected
  computer.
• Try the demo to see the app before pairing your own computer.

Kollab does not create an account for you. Your computer must be online and
running Kollab for the connection to work. Internet access and a Kollab
computer are required for normal use.

Learn more: https://kollabor.ai
Privacy: https://kollabor.ai/privacy
Support: https://kollabor.ai/support

## What's New

First release. Pair your iPhone with your computer and work with your own
Kollab agents on the go.

## Age rating questionnaire draft

Answer based on the actual store build and the hosted `Try the Demo` agent. The
agent is configurable on the user's computer, so do not claim that arbitrary
agent output is filtered or moderated by the phone app.

| App Store Connect item | Proposed answer | Reason / check before submission |
|---|---|---|
| Parental controls | No | No parent monitoring or content restriction controls are provided. |
| Age assurance | No | The app does not verify or estimate a user's age. |
| Unrestricted web access | Yes, conservatively | A connected agent can use tools configured on the user's computer and may return web content. Apple defines this as in-app browsing or freely browsing the web; verify the reviewer-visible demo's tool access. If the demo cannot browse arbitrary pages and the app has no embedded browser, change to No. A Yes answer maps to a 16+ global descriptor. |
| User-generated content | No | Conversations and project data are private to the paired computer; the app does not broadly distribute users' content. |
| Social media | No | There are no public feeds, likes, comments, or content discovery features. |
| Messaging and chat | No | The chat is with the user's own agents, not a feature for users to communicate with one another. |
| Shared location | No | The app does not share a user's physical location. |
| Advertising | No | The app contains no advertising. |
| Dating and relationships | No | The app does not provide dating or relationship features. |
| Profanity, horror, alcohol/tobacco/drugs, medical content, sexuality, violence, weapons, gambling, contests, loot boxes | None in the standard developer demo, subject to review | Check the final demo's model, prompts, tools, and output. The phone app does not control arbitrary content from user-configured agents. Select a frequency if the shipped demo regularly includes a listed category. |

Do not select a Kids category. Keep the calculated rating or use a higher
override only if the actual store demo and audience justify it. Apple's current
definitions and questionnaire are in [Age ratings values and definitions](https://developer.apple.com/help/app-store-connect/reference/app-information/age-ratings-values-and-definitions)
and [Set an app age rating](https://developer.apple.com/help/app-store-connect/manage-app-information/set-an-app-age-rating).
