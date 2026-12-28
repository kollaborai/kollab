# Reproduce #2794

Use a full checkout, Git and the workspace Python 3.14 development environment. Activate that environment before isolating HOME. Run from the repository root. The CI checks use only the standard library and Git. The hook scan covers tracked runtime files and direct rebinding of the same variable, including a keyword payload. Aliases and arbitrary attribute targets are outside it.

```sh
python scripts/verification/check_hook_results.py --ref 20e7c785e4^1  # expect exit 1
python scripts/verification/check_hook_results.py --ref 20e7c785e4
python scripts/verification/check_hook_results.py
python scripts/verification/tmux_map.py > features.tsv
python scripts/verification/layout.py 25eadd9f0^1 2490 2492 --head 25eadd9f0  # expect exit 1
python scripts/verification/layout.py fb1e4c91cf 2794
```

For a batch pass all issue numbers. The path check only covers added Python unit files. It cannot infer whether an edit to an existing test adds unrelated scope. The feature map inspects setup, steps, teardown, shell patterns and waits without executing commands. At the experiment head, 197/214 specs start the app. A shell exit can be a check. Inspect the JSON before running a scenario.

```sh
for spec in lint_hub_plugin_clean lint_hub_remaining_ruff lint_hub_vault_clean mypy_hub_optional_types
do
  bash tests/tmux/lib/test_runner.sh "tests/tmux/specs/$spec.json" || exit 1
done
```

To falsify the checks in a scratch copy, set a positive pattern to `.*`, feed Ruff an unused import, or replace the startup command with `python -c 'pass'`. The map, lint step and status wait respectively must fail. For readiness, remove the ready signal or pass 30 seconds to the probe in `plugins/hub/plugin.py`. The changed tests must reject both. For the path regression use the changed role test against the original `scripts/role_evals.py` on POSIX.

```sh
python scripts/verification/run.py replay
python scripts/verification/mutations.py
python scripts/verification/run.py benchmark
TMPDIR="$(python -c 'import pathlib,tempfile; print(pathlib.Path(tempfile.gettempdir()).resolve())')" python scripts/verification/run.py changed
```

The replay exports both historical trees, overlays the same new test and accepts only the expected old failure followed by success. The panel exports committed HEAD and overlays the current contract file. Use a clean checkout. Run the timing commands on macOS or Linux. Both export the pinned baseline, overlay current changed files in the second arm and suppress bytecode writes. The measured interval excludes archive creation. A canonical temp path keeps the old role test green. The revised test supplies its own alias. Removing the routing assertion in a scratch checkout should make the panel exit nonzero with `omit-auto` among the survivors.

## Full sample

Run in a disposable checkout at the revision being profiled with dependencies already installed. Use an offline runner. The macOS sample used an additional outbound sandbox allowing loopback. That blocked process inspection and nested sandbox tests. The second sample ran those six separately in a fresh isolated HOME. The 429 pytest subtests were not double-counted.

```sh
scratch=$(mktemp -d)
export HOME="$scratch" USERPROFILE="$scratch" KOLLAB_NO_KEYRING=1 KOLLAB_PICKER_WARM=0
export KOLLAB_PROJECT_ROOT="$scratch/project"
mkdir -p "$KOLLAB_PROJECT_ROOT"
python -m pytest -q -n 4 tests/unit --junitxml="$scratch/unit.xml" --durations=40
python scripts/verification/profile_suite.py "$scratch/unit.xml" --ref HEAD
python scripts/repeat_changed_tests.py --base fb1e4c91cf --runs 20 --jobs 2
```

Use the matching revision with each XML. File buckets overlap and match names only. Baseline case counts and seconds were network 1,656/335.75, issue 1,757/133.56, plugin/config/command 1,403/112.19, tool/shell/code service 1,378/84.50, hub/message 2,317/64.19, provider/LLM 1,684/60.69, engine 179/45.15, process 367/36.75 and terminal 547/29.15. XML contains local paths. Keep it private.

The AST inventory covers 1,355 test files and 12,207 functions. It found 396 sleep callers in 168 files, 117 without a recognized direct check, 3,311 with one, 201 with at least four named mock constructors or patches, and 1,409 with at most two statements. Helpers, aliases and nested bodies confound these indicators. The two removed waits reduced the sleep count to 394. No threshold blocks a PR.

## Local instruction pilot

With an already installed local `qwen2.5:7b` (sample model ID `845dbda0ea48`), start a loopback Ollama server with `OLLAMA_HOST=127.0.0.1:12594 ollama serve`. Run `python scripts/verification/ablate.py`. It makes twelve stateless local requests with no tools or file access. It passes only the proposed path and expected issue to a fixed grader. The seeds, paired prompts and predeclared threshold are in the script. Each task scored 3/3 with the naming clause and 0/3 without. This is a filename-choice pilot with a single local model. It cannot decide whether a full instruction bundle improves implementation quality.
