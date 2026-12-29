# Google Play listing draft

## Store listing metadata

| Field | Draft | Character count / limit |
|---|---|---:|
| App name | `Kollab` | 6 / 30 |
| Short description | `Control your own coding agents from your phone, paired with your computer.` | 74 / 80 |
| Full description | See below | 1,104 / 4,000 |
| Category | Tools | — |
| Privacy policy | https://kollabor.ai/privacy | — |
| Support | https://kollabor.ai/support | — |

## Full description

Kollab lets you control the AI agents running on your own computer from your
phone.

Pair your phone with Kollab on your computer, approve the connection there, and
continue a task away from your desk. Chat with your agents, review project
context, use supported terminal and file features, and join voice sessions.

Your computer does the work. Agent tools, project files, provider accounts, and
credentials stay on the computer. The phone is a controller for your computer,
not a remote desktop.

PhoneLink uses end-to-end encryption between your phone and computer, with TLS
in transit. A relay routes encrypted traffic and connection metadata but cannot
read the chat or voice content.

• Pair by scanning a one-time QR code and approving the phone on your computer.
• Revoke a phone's access from the computer at any time.
• Try the demo before connecting your own computer.

Kollab has no phone-app account. Your computer must be online and running
Kollab for normal use. Internet access and a Kollab computer are required.

Privacy: https://kollabor.ai/privacy
Support: https://kollabor.ai/support

Publish this listing only after confirming that the corresponding demo flow is
available in the submitted build. Google Play's current listing limits are in
[Create and set up your app](https://support.google.com/googleplay/android-developer/answer/9859152?rd=2).

## What's New

Paste this release note inside the matching language tags in Play Console:

```text
<en-US>
First release. Pair your phone with your computer and work with your own Kollab agents on the go.
</en-US>
```

Release note text: **97 / 500 characters**. See Google's [release notes
guidance](https://support.google.com/googleplay/android-developer/answer/9859348?hl=en).

## Target audience and content rating

- **Target audience:** Adults, 18+; this is a developer tool and is not designed
  for children. Do not select any child age group.
- **IARC content questionnaire:** For the standard developer demo, declare no
  sexual content, violence, gambling, or user-to-user social features only
  after reviewing the final model, prompts, and tools. There is no public UGC
  feed, dating, advertising, or in-app browser. The phone app can display output
  from agents configured on a user's computer, so the final IARC answers must
  reflect the reviewer-visible demo rather than assuming all possible agent
  output is moderated.
- **Web access:** If the hosted agent can retrieve arbitrary web pages, answer
  the relevant IARC web-access question Yes. If it cannot and there is no
  embedded browser, answer No.

Google Play assigns regional content ratings from the completed IARC
questionnaire. See [Content ratings](https://support.google.com/googleplay/android-developer/answer/9898843?hl=en)
and [target audience guidance](https://support.google.com/googleplay/android-developer/answer/9859455).
