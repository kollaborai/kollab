# CI flake catcher

When a CI run succeeds after a retry, the flake catcher inspects failed jobs from
prior attempts and opens or updates an issue for each recorded failure. It reads
pytest failure summaries, Vitest test failures, and browser acceptance runner
failures. Browser suites count only when their artifact folder is under
`kollab-browser-results`; the runner's own tests use temporary folders and do
not create flake issues. Repeated failure names are recorded once per attempt.

Browser checks that collect console errors ignore messages originating from
Vite's development client. Application errors and failed resource requests
remain visible to the checks.
