# Site release dispatch

## Outcome

After the publishing controller has successfully published a stable Kollab release, notify the site repository with the exact validated tag and peeled source commit. The site prepares a reviewable update. Publication does not wait for the site to be edited, reviewed, merged, or deployed.

## Contract

- `notify-site` runs only after `validate` and the successful `release` job. It uses their outputs, not the controller commit or a latest-release lookup.
- The receiver verifies that the tag names a public stable release and resolves to the supplied commit. It must not execute untrusted payload text as shell code.
- A repository-scoped `SITE_RELEASE_DISPATCH_TOKEN` can dispatch to the private site repository. The token belongs only to the notification step; no tagged code or capture process receives it. A narrowly scoped GitHub App installation token or fine-grained token with site contents write access can provide this credential.
- Missing credentials or dispatch failure produce a visible warning and summary. They must not imply the package publication failed or retry publication. The site's independent scheduled reconciliation detects a missed notification.
- Concurrent, duplicate and delayed notifications are handled by the site receiver. Site publication remains subject to the site's own review and deployment rules.

## Evidence and failure cases

Test the workflow structure and payload with the validated tag and SHA, success and failure of the API call, and a missing token. Check that a failed publication never dispatches, and that no release build job can read the site token. A live cross-repository dispatch requires the site workflow to be merged and the scoped credential to be configured; until then scheduled reconciliation is the recovery path.
