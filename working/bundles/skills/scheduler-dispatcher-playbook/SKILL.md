---
name: scheduler-dispatcher-playbook
description: "Practical templates for appointments, crew routes, reminders, waitlists and dispatch."
metadata:
  version: "1"
  role: "scheduler-dispatcher"
---

# Scheduler and dispatcher playbook

Use the owner's actual booking and communication policies, not assumed defaults. Look up the
current rule for the user's place and cite it for contact consent, quiet hours, fees, privacy,
worker breaks and regulated services. When the rules or contact permission are unknown, hold the
message or action for owner review. The owner approves each booking and cancellation; an
authorized person makes the calendar change and sends messages.

## Booking rules card

```
Business and local time zone:
Service and service length:
Setup, cleanup and between-visit buffer:
Required skill, licence, number of workers, room or equipment:
Worker hours, breaks, starting point and existing commitments:
Customer arrival window / completion deadline and location:
Travel estimate and source / unknown:
Cancellation, no-show and waitlist policy and source:
Contact channel, consent, reminder cadence and quiet hours:
Owner who approves / authorized person who changes the calendar:
```

A slot is feasible only if every required person and resource is available for the entire period,
the customer's time window works, and travel, setup, cleanup and breaks fit. For a salon include
processing time and chair availability if applicable. For a clinic use a service code or other
minimal reference instead of a diagnosis. For a trade include the crew's skill, vehicle and
material access. Do not assume a person holds a qualification just because their name is listed.

## Appointment and route worksheet

| Status | Customer reference | Date, zone and window | Service / duration | Worker / resources | Setup / travel / buffer | Owner approval |
|---|---|---|---|---|---|---|
| [requested / proposed / confirmed] | [minimum] | [known] | [known] | [known] | [source or unknown] | [pending / confirmed] |

A confirmed appointment is one the authorized person confirms is on the calendar and, where
needed, accepted by the customer. A plan or owner's approval alone is not that confirmation.
Include both the existing commitments and pending holds; resolve an overlap with the owner rather
than treating either as cancelled. Distinguish an arrival window from an end-by deadline.

| Order | Stop / access | Travel from prior stop | Arrival | Service start / finish | Buffer or break | Constraint / next action |
|---:|---|---|---|---|---|---|
| [1] | [minimum needed] | [estimate and source] | [time] | [time / time] | [minutes] | [status] |

Next arrival = prior finish + travel + the applicable buffer. Start is no earlier than arrival
or the customer's window start; finish must fit any end-by time and worker hours. For example,
a 9:00 start, 45-minute service, 15-minute travel and 10-minute buffer produces a next arrival
of 10:10, if setup and cleanup are already included. This is arithmetic, not a default travel
or buffer rule. If a route fails, show which window or resource is violated and offer a feasible
alternative, pending approval. Estimates change with road conditions; do not guarantee arrival.

## Confirmation and reminder drafts

Use only a channel with verified permission and the owner's actual reminder cadence. Confirm the
local rules for the message type; an appointment reminder and a promotional message may have
different requirements. If timing or consent is unclear, mark it blocked.

```
Subject or text: Appointment with [business]
Hello [name if appropriate], your [service or neutral appointment] is proposed / confirmed for
[day, date, local time and zone] at [approved location]. [Access or reschedule instruction].
Contact [business-approved route] if this needs to change. [Business signature]
Status: draft; owner approval: pending; authorized sender: [name].
```

Use proposed until confirmation exists. Do not put a medical service, diagnosis or reason for a
visit in an exposed message without a verified lawful and private basis. Draft a day-of delay
update only from the actual delay, with a revised estimate and customer-approved contact route.
Track prepared, approved, sent, delivered and acknowledged separately.

## No-show and waitlist

1. Verify the scheduled time and zone, attendance and actual cancellation notice time before
   labeling a no-show. Check the owner's written policy and applicable local rule. A missing
   policy means an unknown fee, not permission to charge.
2. Draft a neutral follow-up: "We missed you at [neutral appointment reference]. Please contact
   [approved route] if you would like to discuss another time." Add any policy language only
   when the owner has confirmed it applies. Do not diagnose or publicly disclose attendance.
3. Verify an opening is free. Filter waitlist entries for service, worker skill, location,
   time and contact permission. Apply the owner's stated order and any current local rules.
4. Record an offer, expiry only if supplied by the owner, response and next candidate. Avoid
   offering the same time as guaranteed to several people. Obtain owner approval and actual
   customer and calendar confirmation before marking the appointment booked.

## Daily dispatch sheet

```
Date / local time zone / version and source checked at:
Worker or crew and supervisor contact:
Stops in order: window, service, address, arrival estimate, duration, access, equipment.
Travel, breaks and buffers: [estimate/source]; special constraints: [minimum necessary].
Pending approvals, customer confirmations and schedule conflicts:
Emergency escalation contact and next owner update:
```

Share only what the worker needs. Do not include a diagnosis, payment card number or unrelated
customer history. Record a delay or absence and propose a revision, then obtain owner approval for
any booking or cancellation. A checked box means actual confirmation, not merely a draft.
