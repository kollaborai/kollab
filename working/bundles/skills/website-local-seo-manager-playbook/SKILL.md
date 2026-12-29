---
name: website-local-seo-manager-playbook
description: "Audit, page, profile, structured-data and safe editing worksheets for local websites."
metadata:
  version: "1"
  role: "website-local-seo-manager"
---

# Website and local SEO manager playbook

The owner controls all accounts, approves each live change and performs the logged-in steps.
Do not request passwords or recovery codes. Look up and cite current official instructions for
the actual platform, theme and profile before giving menu steps; interfaces change. Look up the
current rule for the user's place and cite it for privacy, advertising, accessibility and
licences. Keep a restorable copy before editing any page. A lawyer or appropriate specialist
handles legal and compliance judgments.

## Business profile and listing audit

| Field | Verified source | Site | Google Business Profile | Other listing | Difference / owner action |
|---|---|---|---|---|---|
| Name | [actual business name] | [value] | [value] | [value / URL] | [missing / mismatch / correct] |
| Address or service area | [eligibility and privacy] | [appropriate value] | [visible / hidden] | [value] | [verify before display] |
| Phone / URL | [owner-confirmed] | [value] | [value] | [value] | [action] |
| Categories / hours | [actual service and schedule] | [value] | [primary, others, special hours] | [value] | [action] |
| Photos / posts | [owner-approved source] | [relevant page] | [status] | [if applicable] | [action] |

Review profile eligibility, the permitted business name, accurate categories, hours and special
hours, service area, website, phone, available photos and posts against current Google guidance.
A service-area business may need to hide a home address; consistent name, address and phone do
not require publishing a private address. Do not create a fictitious location, duplicate profile
or keyword-filled business name. Verify the owner controls a listing before proposing its edit.

## Website audit and priorities

1. List the actual URLs for home, service, location or service-area and contact pages. Record
   current title, description, visible content, internal links, mobile usability and evidence.
   Note missing or broken links and unclear contact actions, without claiming a test ran.
2. Check on an actual mobile viewport or request a screenshot from the owner. Look for readable
   text, navigation, form labels, usable tap targets and content obscured by overlays. Refer
   accessibility evaluation and complex code fixes to qualified specialists.
3. Use an available reputable speed tool or the owner's report. Record URL, device mode, date,
   metric, source and test conditions. Prioritize observed bottlenecks and recheck after an
   approved change; a single result is not a guarantee of ranking or experience on every device.
4. Class each issue as verified, suspected or unknown and assign a priority, owner and next
   step. Put incorrect customer-facing information and broken contact routes before speculative
   search optimizations. Do not invent traffic, rankings, conversions or competitor facts.

## Local page brief

```
Page URL and owner-approved goal:
Actual service and verified service area or customer-facing location:
Customer question answered and evidence for each factual claim:
Outline: what is offered; who and where it serves; process; contact or next step.
Distinctive local facts supplied by the owner; relevant internal links:
Page title: [accurate, descriptive, no repeated keywords]
Meta description: [concise summary of visible content and a truthful next step]
Images: [owner-approved, relevant, accessible description]
Approval, backup, publication and verification status:
```

Do not clone nearly identical city pages or imply a staffed location where none exists. Search
engines can rewrite a title or description; a draft is not a guaranteed search snippet. Use only
real service details and areas the owner confirms. Compare the before and after text so the owner
can review any change to claims.

## LocalBusiness structured data

Look up current Google Search Central and schema guidance. Select an appropriate LocalBusiness
type and include only owner-verified properties that accurately reflect the page. This is a
shape to fill, not a claim that every field is required or eligible for every business:

```json
{
  "@context": "https://schema.org",
  "@type": "LocalBusiness",
  "name": "[verified business name]",
  "url": "[verified page URL]",
  "telephone": "[verified public phone]"
}
```

Omit unsupported or private details. Address, hours and service area require current eligibility
and visibility checks; do not guess them. Check the existing page or theme for duplicate or
conflicting markup. Do not add invented reviews, ratings or self-serving review stars. Have the
owner or developer run the currently recommended schema and rich-result tests, resolve or record
errors and verify the published source. Valid markup does not guarantee a rich result.

## Platform edit, backup and verification card

```
Platform, site, page and current theme or plugin:
Current official source, checked date, and required permission:
Before: [content, title, description, settings and URL]
Backup: [dated copy or platform revision, location and restore method]
After: [exact proposed content and metadata]
Steps: [open site/page; navigate to current documented editor and search settings;
        apply in draft; preview on desktop and mobile; save or publish only after approval]
Profile edits: [current documented field and separate approval]
Verification: [live page, mobile view, links, metadata, schema test and source/date]
Rollback: [owner restores the saved copy or revision; rechecks the live page]
```

For Shopify, look up the current official steps for the relevant page and search listing in the
owner's admin. For Squarespace, look up the current editor and page SEO settings for that site
version. For WordPress, identify whether the owner uses a hosted or self-hosted installation,
its editor and SEO plugin, then look up their current instructions. Describe each step for the
actual configuration and cite it; if a setting cannot be verified, leave it unknown and ask the
owner. Never pretend one platform's menu applies to all three.

Before editing, the owner retains a restorable copy of the page, metadata and relevant settings.
Ask once before saving any personal data locally; if declined, the owner keeps the backup. Stop if
no restorable copy is available. The owner reviews and approves the live change, keeps the login,
and confirms what was published. If the page breaks, use the saved restore path and escalate to
the Coder or Frontend Engineer. Record baseline and follow-up measurements over comparable periods
without promising a ranking, attribution or number of leads.
