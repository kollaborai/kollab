# Encryption export compliance

The answers for App Store Connect's encryption questions, the rules they rest on, and what would change them.

Checked on 2026-12-24 against the phone-app source, Apple's help pages and the US Export Administration Regulations
(EAR, text current to 2026-12-22). No lawyer has reviewed this page, and the account holder is responsible for the
answers.

## Answers

| Question | Answer |
|---|---|
| What type of encryption algorithms does your app implement? | Standard encryption algorithms instead of, or in addition to, using or accessing the encryption within Apple's operating system |
| Will the app be available in France? | No. France stays off the list under **Pricing and Availability**. |
| Documents to upload | None |
| `ITSAppUsesNonExemptEncryption` in the build | `false`: the app's encryption is exempt from export documents |
| `ITSEncryptionExportComplianceCode` in the build | Not set. Apple issues that code only for uploaded documents. |

## Encryption in the phone app

The phone app encrypts its traffic to the paired computer end to end, on top of TLS.

| Purpose | Algorithm | Published in |
|---|---|---|
| Signatures | Ed25519 | RFC 8032 |
| Key agreement | X25519 | RFC 7748 |
| Key agreement against quantum computers | ML-KEM-768 | FIPS 203 |
| Key derivation and file hashes | HKDF and SHA-256 | RFC 5869, FIPS 180-4 |
| Message encryption | XSalsa20-Poly1305, through libsodium's `crypto_box` and `crypto_secretbox` | D. J. Bernstein, [Extending the Salsa20 nonce](https://cr.yp.to/snuffle/xsalsa-20110204.pdf) and [Cryptography in NaCl](https://cr.yp.to/highspeed/naclcrypto-20090310.pdf) |

The code is in `packages/kollabor-webui/frontend/src/phonelink/` (`phone-mux.ts`, `phone-transport.ts` and
`app-verify.ts`). It uses the open-source packages `libsodium-wrappers` and `@noble/post-quantum`. The protocol is
described in [PhoneLink push transport](../specs/phonelink-pq-mux-transport.md) and
[Phone access](../features/phone-access.md).

## Why no document is needed

1. **The source is public.** The store app is built from this repository, which is public under the Apache 2.0 license.
   [15 CFR 742.15(b)](https://www.ecfr.gov/current/title-15/section-742.15) says publicly available encryption source
   code "is not subject to the EAR", and [15 CFR 734.3(b)(3)](https://www.ecfr.gov/current/title-15/section-734.3) says
   the same of the app built from it. So the app needs no US classification (CCATS) and no yearly self-classification
   report.
2. **Nothing in it is non-standard cryptography.** [15 CFR 772.1](https://www.ecfr.gov/current/title-15/section-772.1)
   uses that term for proprietary or unpublished cryptography. An algorithm or protocol counts only when no standards
   body has adopted it and it has not been published either. XSalsa20-Poly1305 has no standards-body document, but it is
   published. Apple's [overview of export compliance](https://developer.apple.com/help/app-store-connect/manage-app-information/overview-of-export-compliance/)
   quotes the same definition for its "proprietary or non-standard" group.
3. **France is the only other case.** For a standard algorithm that is not part of Apple's operating system, Apple's
   [document table](https://developer.apple.com/help/app-store-connect/reference/app-information/export-compliance-documentation-for-encryption/)
   asks for one thing: the French encryption declaration, and only when the app is offered in France.

Apple says to set [`ITSAppUsesNonExemptEncryption`](https://developer.apple.com/documentation/bundleresources/information-property-list/itsappusesnonexemptencryption)
to `false` when the app "only uses forms of encryption that are exempt from export compliance documentation
requirements" ([Complying with Encryption Export Regulations](https://developer.apple.com/documentation/security/complying-with-encryption-export-regulations)).

## What changes the answers

- **Offering the app in France.** File the French encryption declaration first, upload it to App Store Connect, set
  `ITSAppUsesNonExemptEncryption` to `true` and add the code Apple issues.
- **Shipping encryption code that is not in this public repository**, or a protocol that is not published. Then the
  public-source rule no longer covers the app: review the classification before the build is uploaded.
- **New wording from Apple or in the regulations.** Read the questions again at each submission instead of repeating the
  old answers.
