# App Review notes

Paste the text below into the review notes of App Store Connect and of Google Play Console. Attach one image with
both QR codes. `scripts/review_computer/README.md` has the commands that print the links and the QR codes, and that
start the second computer.

Replace `[LINK 1]` and `[LINK 2]` only on those pages. Anyone with a link gets into its review computer, so the links
never go into this file, an issue or a pull request. The App Store field holds 4000 characters.

Before each submission, pair a phone with each link and follow the notes once.

---

With Kollab you chat with AI agents that run on your own computer, and use its terminal and project files. There are
no accounts, purchases or ads.

TRY IT WITHOUT A COMPUTER
Tap Try the Demo on the first screen. It is a sample project inside the app and needs no computer. Its agent's
answers are scripted.

TRY IT WITH A REAL COMPUTER
We keep a review computer running for you.
1. Tap Pair a Computer. The button is on the first screen, and at the bottom of the demo. The app says where messages
go and asks you to agree, once.
2. Tap Scan QR Code and scan the first code in the attached image. Or tap Paste Link Instead, paste this link and tap
Link This Phone:
[LINK 1]
3. The phone pairs by itself, usually in under 30 seconds. You do not need to approve anything on a computer.
4. Send any message. The agent runs a real command there and tells you what it found. Its answers come from a script,
so every question gets the same one.
5. Tap Session at the top. Terminal is a real shell on that computer. Code Editor opens its files: tap Browse files,
then checkout.py. Git shows the change.
6. To leave, open the menu at the top left, tap Settings, then Computers, then Unpair This Phone.
The link works again after you unpair or reinstall. It holds one phone at a time. For a second device, use the second
code or this link:
[LINK 2]

PERMISSIONS
Camera: to scan the pairing QR code, and for Take Photo when you attach a picture to a message.
Face ID: locks the app after five minutes in the background, and can confirm an agent's commands. Both switches are in
Settings, then Security.
Microphone: only for voice mode, which needs a Mac with Apple silicon as the paired computer. The review computer is
not a Mac, so there the microphone button says so.

APPS
The Apps page lists tools for the agents on the computer: MCP servers, command-line tools and skills. They install on
the computer, never on the phone, and nothing there is sold. The review computer cannot reach the internet, so adding
one there does not work.

HOW IT WORKS
All of the app's code and screens are inside the app. It downloads no code. Commands run on the paired computer, never
on the phone. It is not a remote desktop: it does not show or control that computer's screen.
Everything between the phone and the computer is end-to-end encrypted. Our relay passes it on and cannot read it.
What you type goes to your own computer, which uses the AI provider its owner chose there.

Support: https://kollabor.ai/support
Privacy: https://kollabor.ai/privacy
