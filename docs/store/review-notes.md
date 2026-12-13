# App Review notes template

Fill the bracketed pairing values after the review computer is provisioned.

## App purpose

Kollab is a phone controller for AI agents running on the user's own Kollab
computer. It is not a remote desktop. Agents, tools, provider accounts,
credentials, and project files remain on the computer. The reviewer can use
**Try the Demo** on the start screen (#2148) to access the reviewer-visible demo
computer without setting up an account.

The phone does not download or execute agent/tool code. The shared app UI bundle
is served by the paired computer, signature-verified, and cached by the phone;
agent tools and project work run on the computer.

## Demo steps

1. Launch Kollab and tap **Try the Demo**.
2. Wait for the hosted review computer to connect.
3. Open the demo agent and send a short coding or planning prompt.
4. Review the response, then try the terminal or files screen if available in
   this build.
5. To test a real pairing, open PhoneLink on the review computer, scan its QR
   code in Kollab, and approve the phone on the computer.

## Hosted review computer

- Open Kollab.
- Tap **Pair a Computer**.
- Type the pairing code below, or scan the QR code below.
- Wait for the computer to connect. The review pairing is approved automatically.
- Open the chat and send a short message. Then open **Terminal** and **Files** to try the workspace.
- Pairing code: **[ADD THE REVIEW PAIRING CODE]**
- QR code: **[ADD THE REVIEW QR CODE]**
- Host/build: **[ADD REVIEW HOST NAME AND BUILD SHA]**
- Available until: **[ADD REVIEW WINDOW END DATE AND TIME WITH TIME ZONE]**
- Reset/revoke contact: **[ADD OWNER CONTACT]**

The review invite is persistent during the review window. Resetting the
container clears its workspace and pairings; request a fresh invite after it
restarts. Do not put the review token in this file or in public metadata.
Provide pairing details through App Store Connect.

## Privacy, account, and support

- The app has no user accounts, so account deletion is not applicable.
- Revoke a paired phone from PhoneLink on the computer. Revocation removes its
  access; it does not remotely erase the phone's local link record. Deleting the
  app clears that local app container.
- The relay routes end-to-end-encrypted payloads. It can see a source IP,
  pseudonymous peer/session identifiers, a hashed room identifier, message IDs,
  packet sizes, and connection timing; it cannot read chat or voice content.
- Support: https://kollabor.ai/support
- Privacy policy: https://kollabor.ai/privacy
