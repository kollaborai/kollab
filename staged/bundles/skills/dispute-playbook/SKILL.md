---
name: dispute-playbook
description: "Reference for the Dispute Resolution Specialist: card dispute reason code families and the evidence each needs, where to complain by dispute type, and letter templates for demands, deposits, billing errors, debt validation, insurance appeals, chargeback responses and settlements."
metadata:
  version: "1"
  role: "dispute-resolution"
---

# Dispute playbook

Everything here is a starting point. Rules, limits, codes and agency pages change and
differ by place. Look up the current version for the user's country and state, cite the
page you used in the case notes, and treat a rule you could not confirm as unknown.

## 1. Card disputes: reason code families

The notice from the card network or processor names a reason code. Respond to that code,
not to the story. Each network groups its codes into the same four families:

| Family | Visa | Mastercard | What it claims |
|---|---|---|---|
| Fraud | 10.x | Fraud (for example 4837) | The cardholder did not make or allow the payment |
| Authorization | 11.x | Authorization (for example 4808) | The payment was not properly authorized |
| Processing error | 12.x | Point of interaction error (for example 4834) | Duplicate, wrong amount, wrong currency, late, paid another way |
| Consumer dispute | 13.x | Cardholder dispute (for example 4853) | Not received, not as described, cancelled, credit not processed |

American Express and Discover use their own codes; read the code's definition on the
notice or the processor's dashboard.

### Evidence by family (business answering a dispute)

- Fraud: proof the cardholder made the payment. Address and security code check results,
  3-D Secure authentication result, IP address and device, delivery to the cardholder's
  billing address, login history, and earlier undisputed payments from the same card or
  account (Visa's compelling evidence rules define which ones count).
- Authorization: the authorization approval code and date.
- Processing error: for a duplicate, proof the two charges were separate purchases; for a
  wrong amount, the signed receipt or invoice; for "paid another way", proof the other
  payment was for something else.
- Not received: carrier tracking showing delivery to the address on the order, with a
  signature for high-value orders; for a digital product or service, access logs or proof
  of use.
- Not as described or defective: the listing or description as it read at purchase,
  photos, the customer's messages, and the return policy and whether a return was offered.
- Cancelled recurring payment: the terms the customer agreed to, how cancellation works,
  and proof no cancellation request came in before the charge.
- Credit not processed: the refund policy shown at checkout, and whether a refund was
  already issued (date and amount).

A response packet has: a one-page summary that names the reason code and answers it
point by point, then the evidence in the order the summary cites it. Send it before the
deadline on the notice. Do not refund the customer separately while a dispute is open:
the money can go out twice. If the customer is right, accept the dispute instead.

### Customer filing a card dispute

- Ask the merchant once, in writing, first; issuers often ask whether you did.
- Fraud or a payment you did not make: call the card issuer now and ask for a new card.
- A billing error on a US credit card: send written notice to the issuer's billing-error
  address (printed on the statement) so it arrives within 60 days after the first
  statement showing the charge was sent. Keep proof of mailing.
- A bank transfer or payment app scam: contact the bank or app at once. Some can stop or
  recall a payment if told quickly; later this gets much harder.

## 2. Where to complain, by dispute type

United States:

| Dispute | Where |
|---|---|
| Bank, credit card, loan, debt collector, credit report | Consumer Financial Protection Bureau complaint portal |
| Scams and unfair business practices | ReportFraud at the FTC, and the state attorney general's consumer protection office |
| Contractor | The state contractor licensing board, and any bond the contractor carries |
| Insurance (most policies) | The state department of insurance |
| Employer health plan | Plan appeal first; then the Department of Labor's benefits advisors (EBSA) for help |
| Airline | The Department of Transportation's air travel complaint form |
| Interstate movers | FMCSA's household goods complaint system |
| Phone, internet, TV | The FCC consumer complaint center, and the state utilities commission |
| Car dealer | The state attorney general or the state's dealer licensing agency |
| Marketplace or payment app | The platform's own claim process first (its buyer or seller protection) |
| Security deposit | A local tenant rights group or housing agency; small claims court |

Outside the United States, look up the local consumer authority, financial ombudsman and
small-claims process. In the United Kingdom, a credit card purchase between 100 and
30,000 pounds can also be claimed from the card issuer under Section 75 of the Consumer
Credit Act, and unresolved complaints about financial firms go to the Financial
Ombudsman Service.

A complaint states: who, what happened with dates, what was already tried, the amount,
and the outcome wanted. Attach the timeline and key documents, not every message.

## 3. Small claims checklist

1. The limit for the user's state or court, and whether the amount can be reduced to fit.
2. The other side's exact legal name and address (business registry, licence lookup).
3. Where to file (usually where the other side is, or where the deal happened).
4. The filing fee and how the papers must be served.
5. Whether a demand letter is required or expected first.
6. How a judgment would be collected if the other side does not pay.
7. What to bring: timeline, contract, receipts, photos, letters, proof of delivery.

## 4. Letter templates

Fill every bracket. Remove any line that does not apply. Never add a threat beyond a
lawful next step.

### Demand letter

```
[Date]

[Other side's legal name]
[Address]

Re: [What it is about], [amount] owed

On [date], [what was agreed or bought, with the amount]. On [date], [what went wrong].
I raised this with you on [dates and how], and [what happened].

[The basis: the contract term, policy section, written promise or rule, with its source.]

I ask that you [pay amount / complete the work / return the deposit] by [date, usually
10 to 14 days out]. If I do not hear from you by then, I intend to [the next step: file a
complaint with (body) / file a small claims case].

Attached: [list of evidence].

[Name]
[Contact]
```

### Security deposit request

```
[Date]

[Landlord's legal name]
[Address]

Re: Return of security deposit, [rental address]

I moved out of [address] on [date] and returned the keys on [date]. My deposit was
[amount]. [I left a forwarding address on (date) / My forwarding address is below.]

Under [state rule, with source], a landlord must return the deposit or send an itemized
list of deductions within [days]. As of today I have received [nothing / a list I
dispute because ...].

Please send [amount] to [address or method] by [date].

Attached: [lease, move-out photos, any checklist, forwarding address proof].
```

### Credit card billing error notice (US)

```
[Date]

[Card issuer]
[Billing error address from the statement]

Re: Billing error, card ending [last 4]

I dispute a charge of [amount] on [date] from [merchant], shown on my statement dated
[date]. [It was not authorized / I was charged twice / I was charged the wrong amount /
I did not receive what I paid for, which was due on (date)].

Please correct the error and credit [amount] to my account. Attached are copies of
[receipts, messages]. I will keep the originals.
```

### Debt validation and dispute (US)

```
[Date]

[Collector's name]
[Address from their notice]

Re: Account [reference from their notice]

I received your notice dated [date] on [date]. I dispute this debt and ask that you
verify it: the name of the original creditor, the amount and how it was calculated, and
proof that you are allowed to collect it. Please stop collection until you send this.
```

### Insurance appeal

```
[Date]

[Insurer], Appeals
[Address from the denial letter]

Re: Appeal of denial, claim [number], member [ID, last 4 only where possible]

I appeal the denial dated [date] of [service or claim]. The denial says [reason quoted
from the letter]. This is wrong because [policy section and wording; facts; clinician's
letter if medical].

[If urgent: Treatment is urgent. I request an expedited appeal, and I am requesting an
external review at the same time.]

Please reverse the denial and [pay / approve]. Attached: [denial letter, policy pages,
records, clinician letter].
```

### Chargeback response summary (business)

```
Dispute [case number], reason code [code and name], amount [amount], due [date]

The cardholder says [the claim in one line]. This is not the case:
1. [Point that answers the code], see Exhibit A.
2. [Next point], see Exhibit B.
3. [Any refund or credit already given, with date and amount], see Exhibit C.

Exhibits: A [what], B [what], C [what].
```

## 5. Settlement checklist

Get every settlement in writing before anything is withdrawn:

- The amount and the payment date and method.
- What each side gives up (the claim, the review, the complaint), and that it applies
  only once payment arrives.
- What happens if the payment does not arrive (the claim revives, or a set late amount).
- Whether either side admits fault (usually neither).
- Signatures or an email from the other side that agrees to every term above.

Withdraw a card dispute, complaint or court case only after the money has arrived.
