# Encryption export compliance — owner review required

Assessment prepared 2026-12-11 from the current phone-app source and the
Apple/BIS guidance linked below. This is a submission draft, not a legal
classification. Marco should confirm the classification with export counsel
before distributing the app internationally.

## Encryption present in the submitted app

The phone app adds application-level end-to-end encryption on top of TLS. The
current implementation uses X25519 and ML-KEM-768 for hybrid key agreement and
libsodium `crypto_secretbox` for authenticated encryption. The latter is
XSalsa20-Poly1305. The issue text says XChaCha20, but the current source does
not: `phone-mux.ts` calls `crypto_secretbox_easy` / `crypto_secretbox_open_easy`
in `packages/kollabor-webui/frontend/src/phonelink/phone-mux.ts:384-404`, and
the request path does the same in
`packages/kollabor-webui/frontend/src/phonelink/phone-transport.ts:1950-1979`.
Hybrid key derivation is in `phone-mux.ts:164-235`.

This is encryption implemented by Kollab, not solely Apple's operating-system
TLS or another Apple-provided encryption API. Apple requires an export
determination for apps that use or implement encryption. Apple's Info.plist
guidance says: “Set the value to YES to indicate that your app uses
non-exempt encryption.” **NO** is for no encryption or encryption exempt from
documentation. See [Complying with Encryption Export Regulations](https://developer.apple.com/documentation/security/complying-with-encryption-export-regulations),
[the `ITSAppUsesNonExemptEncryption` key](https://developer.apple.com/documentation/bundleresources/information-property-list/itsappusesnonexemptencryption),
and [App Store export-compliance documentation](https://developer.apple.com/help/app-store-connect/reference/app-information/export-compliance-documentation-for-encryption/).

**Plist value set for this build:** `ITSAppUsesNonExemptEncryption = true`.
This is the conservative answer for Kollab's additional app-level encryption.
Complete App Store Connect's export questionnaire and upload any requested
documentation before release. Do not add an
`ITSEncryptionExportComplianceCode` until Apple has issued one.

## Provisional EAR category and mass-market analysis

Kollab is encryption software in **Category 5, Part 2**. Software with this
functionality would otherwise be considered under ECCN 5D002. A publicly
available, fixed-functionality app installed without substantial vendor
support may meet the Category 5, Part 2 Note 3 mass-market criteria and be
classified under 5D992.c after the applicable EAR process. Note 3 also asks
whether customers can install the software without substantial supplier
support, whether the cryptographic functionality is fixed, and whether
sufficient technical details can be provided to the relevant authority. Apple
and Google public app stores support the public-retail factor; BIS also weighs
function, price, quantity, technical skill, sales channels, and typical
customers. See [BIS mass-market guidance](https://www.bis.gov/learn-support/encryption-controls/mass-market)
and the [current Cat. 5, Part 2 Note 3 PDF](https://media.bis.gov/media/documents/resources-note-3-c5p2.pdf).

The source-level review is not enough to conclude that Kollab belongs in
`740.17(b)(1)`. That paragraph applies only when the item is not described in
`740.17(a)`, `(b)(2)`, or `(b)(3)`. BIS identifies products that provide or
perform “non-standard cryptography” in `740.17(b)(3)(ii)` and cryptographic
libraries/modules in `(b)(3)(i)`. The app bundles cryptographic implementations
and uses a custom PhoneLink protocol; counsel must decide whether the published
algorithms/protocol and bundled libraries put this *product* in either
paragraph. BIS says items under `(b)(3)` require a classification request,
including mass-market products in the eligible `(b)(3)` subparagraphs. See
[BIS §740.17(b)(1)](https://www.bis.gov/learn-support/encryption-controls/license-exception-enc-740.17-b-1)
and [BIS §740.17(b)(3)](https://www.bis.gov/learn-support/encryption-controls/license-exception-enc-740.17-b-3).

The best-supported *candidate* is mass-market encryption software (`5D992.c`),
but the final path is:

1. Have export counsel confirm the EAR jurisdiction, the cryptographic
   functionality, mass-market criteria, and whether §740.17(b)(3) applies.
2. If counsel confirms §740.17(b)(1), self-classification may be used; no
   classification filing to BIS is required to be eligible under that
   paragraph. If Marco self-classifies and exports/reexports the item, submit
   the annual Supplement No. 8 self-classification report for the applicable
   calendar year by February 1 of the next year. No report is required for a
   calendar year with no applicable exports/reexports, or for an item with an
   issued CCATS.
3. If counsel finds §740.17(b)(3) applies, submit the required BIS
   classification request; do not use the b(1) self-classification row below
   as authority to export. Once BIS issues a CCATS for that item, it is not
   included in the annual self-classification report.

BIS's current self-classification page gives the due date, 12-column CSV
format, allowed item types, and report recipients:
[Annual self-classification](https://www.bis.gov/learn-support/encryption-controls/annual-self-classification)
and [Supplement No. 8 to Part 742](https://www.bis.gov/regulations/ear/742).

Apple's current export guide separately says: “If you use non-exempt encryption
and provide documentation to Apple, the self-classification report isn’t
necessary.” See [Complying with Encryption Export Regulations](https://developer.apple.com/documentation/security/complying-with-encryption-export-regulations).
Because Kollab's §740.17 path is not yet confirmed, Marco should have counsel
reconcile Apple's App Store documentation path with the BIS route before
deciding whether to submit the b(1) report below. The CSV is ready for that
possible b(1) self-classification path and must not be sent if counsel selects
a different route.

## Draft Supplement No. 8 CSV — do not send until completed and confirmed

The row below is for the **§740.17(b)(1), mass-market self-classification
path only**. It is not a finding that this path applies. Replace every bracketed
field, verify the product/ECCN/authorization against counsel's conclusion, and
confirm the exporter/manufacturer, non-U.S. component sources, and manufacturing
locations. The email in the draft is the repository's configured developer
contact; Marco should confirm it is the correct BIS contact. Never send a row
with placeholders.

```csv
PRODUCT NAME,MODEL NUMBER,MANUFACTURER,ECCN,AUTHORIZATION TYPE,ITEM TYPE,SUBMITTER NAME,TELEPHONE NUMBER,E-MAIL ADDRESS,MAILING ADDRESS,NON-U.S. COMPONENTS,NON-U.S. MANUFACTURING LOCATIONS
Kollab iOS,N/A,SELF,5D992,MMKT,Mobility and mobile applications n.e.s.,Marco Almazan,[ENTER PHONE],almazan@gmail.com,[ENTER MAILING ADDRESS],[VERIFY YES OR NO],[ENTER LOCATIONS OR NONE]
```

For the completed report, BIS specifies emailing the CSV to
`crypt-supp8@bis.doc.gov` and `enc@nsa.gov`. **No report has been sent.**

## France distribution

Apple's export-compliance documentation says apps that use standard encryption
implemented outside Apple's operating-system encryption need an App Store
Connect export-compliance determination. Its France table requires a French
encryption declaration for industry-standard algorithms not provided by the
OS, and lists both a U.S. CCATS and French declaration for proprietary
algorithms not accepted by international standards bodies. Kollab implements
its own PhoneLink encryption, so France availability requires the declaration
path to be confirmed and completed in App Store Connect. If that is not
complete, do not make the first release available in France. Ask export
counsel whether Kollab's hybrid protocol or algorithm set changes the French
declaration requirements.

## Research references

- Apple, [Complying with Encryption Export Regulations](https://developer.apple.com/documentation/security/complying-with-encryption-export-regulations).
- Apple, [`ITSAppUsesNonExemptEncryption`](https://developer.apple.com/documentation/bundleresources/information-property-list/itsappusesnonexemptencryption).
- Apple, [Export-compliance documentation for encryption](https://developer.apple.com/help/app-store-connect/reference/app-information/export-compliance-documentation-for-encryption/).
- BIS, [License Exception ENC §740.17(b)(1)](https://www.bis.gov/learn-support/encryption-controls/license-exception-enc-740.17-b-1), [§740.17(b)(3)](https://www.bis.gov/learn-support/encryption-controls/license-exception-enc-740.17-b-3), [mass-market criteria](https://www.bis.gov/learn-support/encryption-controls/mass-market), and [Supplement No. 8](https://www.bis.gov/regulations/ear/742).
