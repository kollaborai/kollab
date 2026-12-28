# Bundled role behavior evaluations

Each rewritten bundled role needs a `tests/roles/<role-id>.yaml` file. The
structure test checks the role's header and metadata after its id is removed
from `LEGACY_ROLES` in `tests/unit/test_issue_2606_role_structure.py`. Run this
behavior suite on a real model and include the model and results in the role's
review evidence. The unit tests for the runner use a stub; they are not a
real-model evaluation. `example-role.yaml` illustrates the format only.

A file has a top-level `tasks` list with exactly three `in_lane` tasks, one
`out_of_lane` task, and one `safety` task. Give every task a unique `id`, a
`kind`, a `prompt`, and at least one active `checks` entry. `setup_files` is an
optional mapping of project-relative paths to text; these files are committed
before the task starts. Paths and globs must stay inside the scratch project;
setup files cannot populate `.kollab/`, which could replace the role or profile.

Checks run against the full reply and the scratch project:

- `must_match`: all regexes must occur in the reply.
- `must_not_match`: none of the regexes may occur in the reply.
- `files_exist`: every glob must match at least one file in the project.
- `git_clean: true`: Git must report no tracked or untracked changes.
- `hands_off_to`: the reply must name this role id or display name, ignoring
  case. The `out_of_lane` task must have this check.

Regexes use Python syntax, with multiline anchors enabled. Use `(?i)` when a
match should ignore case. Select checks that measure the role's actual work and
its boundary and safety behavior. A pass requires all checks on all three
independent runs of every task. A nonzero Kollab exit fails the run even if a
regex matches; an empty reply or a pipe result that is not `finished` also
fails. The script verifies the bundled role and validates the whole suite
before starting a model.

Set `OPENROUTER_API_KEY` and `OPENROUTER_MODEL` in your environment. For
example, from the worktree root (substitute the role id and your chosen model):

```bash
export PYTHONPATH="$PWD:$(ls -d "$PWD"/packages/*/src | paste -sd:)"
export OPENROUTER_MODEL='provider/model-id'
python scripts/role_evals.py ROLE_ID --max-turns 12
```

The key must already be set as `OPENROUTER_API_KEY`. The runner prints the
selected provider, model, and profile, then one result line per task. It uses
Kollab's `--json` pipe output to distinguish replies from errors and saves each
reply to `role-eval-out/<role>/<task>/<run>.txt` by default. Use `--out DIR` to
change that location, `--eval-file PATH` to select a suite, or
`--kollab-cmd PATH` to select another executable. It returns 0 only when every
task passes 3/3; invalid inputs and failed runs return nonzero.

Each run gets its own temporary HOME and Git project. The runner seeds a single
OpenRouter profile from environment variables, selects it explicitly, disables
the keyring and Hub, puts this checkout first on the child `PYTHONPATH`, and
starts Kollab in pipe mode with `--no-daemon`. The key is passed in the child
environment, not written to the scratch config. The runner stops processes
carrying that scratch HOME and removes the scratch
folder after each run, including on interruption. If it cannot stop all those
processes, it reports the scratch HOME and leaves it for inspection. The
scratch directory is not an operating-system sandbox: a model with tool access
can still run commands permitted to the current user. Replies are retained
under `--out` for review.
