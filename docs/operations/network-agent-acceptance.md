# Network agent acceptance records

This ledger separates source-mode evidence from installed-package evidence. The
records below are historical proof for their identified snapshots and release;
they do not transfer acceptance to another source revision or package build.

## Source-mode acceptance

- Source identity: the controlled recovery snapshot manifest had SHA-256
  `77b9db446b4667f8f2bc42682b950c41ef6fb6a37fcdf5abc6e7f74725a9f29b` and was
  verified on both test environments. The source Git commit was not recorded;
  this manifest is the available exact snapshot identity.
- Run: `5e3bb21411d946c682d0f33a1fa49466`, task
  `c9ca8c71a3db796d6046e23a4b834559`, through `https://kollabor.ai`.
- Result: the remote file was 48 UTF-8 bytes with SHA-256
  `ea72847ad2b5276d82e5d47f952ed6504e8d7edef311a556539c4f95e51cee55`.
  Correlated result `c07f7b5b582f263812d287e33c39d562` was received by the
  sender with content SHA-256
  `7f98957c96bd9431f4bf0139853080c9e1bcf5cc0b2bd4151f57dd4a8520ca28`.
- Boundary: this proves the recorded source snapshot's live file exchange and
  correlated result. It does not establish attached-terminal command
  acceptance, cancellation followed by fresh work, live negative cases, or
  installed-package acceptance. The full frozen harness stopped before model
  submission; the successful pilot used owner-bound RPC control.

## Installed-package acceptance

- Package identity: `kollab==0.10.1`, installed into fresh environments with
  `pip install kollab==0.10.1`.
- Published universal wheel: [`kollab-0.10.1-py3-none-any.whl`](https://files.pythonhosted.org/packages/40/af/036c25b2e4b1513c5d88ea87533a9bd90b7738ccdd2038e6eab17249727c/kollab-0.10.1-py3-none-any.whl), SHA-256
  `059a00c46ff989bfed1efc19e7bac65b16a4fbf1f18ad1f518ae98d8870a0b85`.
  The published source archive is `kollab-0.10.1.tar.gz`, SHA-256
  `0f305ee43aefe6ce6238231c5d2b888718f3ed74de47573e04a769bb4d62cc56`.
- Runs `c947b361acf84fe09c2eeb58b2f6c329` and
  `dbcd34d61ae04ded8a73268bcb771268` passed the documented conversation checks
  against the public and self-hosted origins. A fresh non-operator issuer also
  completed enrollment from the installed package.
- Artifact boundary: the published archive digests identify the release files.
  The run records do not include a digest captured from each installed
  environment, so they do not prove which archive bytes each installer
  consumed. The source manifest above is a different artifact and is not the
  source commit for this package release.

## Reviewed change boundary

No live source-mode or installed-package run was performed, according to the
PR record for #1803. No controlled run record ties that reviewed change's head
to the source snapshot or package artifact above. Therefore, the source-mode and
installed-package records in this ledger are historical evidence only; they do
not establish acceptance for the #1803 head or any later source revision.

For a future reviewed version to claim both forms of acceptance, retain the
reviewed source commit and snapshot manifest, the installed package filename
and digest captured from each environment, run and task identifiers, result
artifact digests, and the exact checks passed or skipped. Keep source-mode and
installed-package outcomes separate.
