# Network agent acceptance records

Use this guide whenever reporting live acceptance of network agent behavior. Keep
source-mode and installed-package runs as separate records: one does not prove the
other. A version string, a staged copy, a successful preflight, or a run launched
without its evidence bundle does not establish acceptance.

Store the record and its evidence bundle in the private acceptance-evidence area
for the run. Do not commit credentials, private keys, raw prompts containing
secrets, or private workspace contents. Redact sensitive values before saving
logs; hash the saved, redacted files and list those hashes in the record. Record
failed, skipped, and unrun checks explicitly. Never change a failed or missing
check to passed based on a later run; create a new run record instead.

Each record should identify:

- A unique run ID, UTC start and finish times, operator-controlled machine labels,
  Kollab version shown by the process, Python version, and the exact command used
  to launch each participant.
- The acceptance scope and check names, with `passed`, `failed`, `skipped`, or
  `not run` for each check. Include the observed result and the path and SHA-256
  of each supporting log, manifest, or output artifact.
- The source or installed artifact identity for every participant, as described
  below. Record each host independently; matching version strings do not prove
  matching source or package contents.
- A final outcome and remaining gaps. Mark acceptance passed only when every
  required check in the stated scope passed against the identified inputs.

## Current-source acceptance

Run from the intended source checkout on each participant. Before launching,
record the source commit, whether the worktree is clean, and the source tree state. For a clean tree, the commit SHA identifies the checked-in source; also
record the SHA-256 of the source manifest used to stage or verify that tree on
each participant. The manifest must list relative file paths and each file's
SHA-256, including generated launch artifacts that the run uses. Verify and
record that the manifest digest and every listed file digest match on each
participant. Record the exact interpreter and launch command so the evidence
identifies the process that actually ran.

Do not call a dirty checkout “current source” based on its commit alone. Either
make and verify a clean source snapshot, or record the complete tracked diff,
untracked-file manifest, and their hashes alongside the commit; identify that
run as a modified-source candidate. Never imply the candidate equals the named
commit. Preserve the source identity record with the run evidence, not only in a
mutable issue or pull request description.

A current-source record must include the run ID, commit SHA, clean/modified tree
state, source manifest SHA-256, per-participant manifest verification result,
launch command, and the individual acceptance check results. If any participant
cannot be tied to the recorded source identity, report that source acceptance
was not established.

## Installed-package acceptance

Install the package into a fresh, isolated environment on each participant using
the exact release artifact under test. Record the distribution version and name,
wheel filename, wheel SHA-256, source/index from which it was obtained, and the
installation command. Verify the installed metadata and executable path from
each environment; record the command output and hashes of the redacted evidence.
If the artifact is not a wheel, record its exact filename, format, and SHA-256
instead. A version string alone is insufficient to identify an artifact.

Record the exact launch command and confirm that the running process resolves to
the environment and package whose artifact digest is recorded. Include the same
per-check outcomes, participant labels, UTC times, and evidence hashes required
above. Keep the installed-package run separate from any source checkout or source
manifest used to build or inspect the release. If the installed artifact digest
cannot be verified, report that installed-package acceptance was not established.

## Reporting the result

For network-agent work covered by this guide, completion requires separate
current-source and installed-package live runs against the exact current build,
even when the task did not list the runs as acceptance criteria. If either run
cannot be performed, report the work as incomplete and identify the missing
run; do not report live acceptance as complete.

Summarize source-mode and installed-package outcomes separately, naming their
run IDs and exact source or artifact identities. Link each claim to its saved
record and hashed evidence. State which checks passed and list every failed,
skipped, or not-run check. Do not claim a current-version acceptance result when
the evidence identifies only a different commit, an unverified staged copy, or
an artifact with an unknown digest. If no controlled run exists for a mode, say
that acceptance for that mode is not established.
