"""Required platform and packaged-runtime gates for agent shell sandboxing."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_ci_runs_sandbox_tests_on_macos_and_installs_linux_sandbox_dependencies():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")

    assert "agent_shell_sandbox:" in workflow
    assert "kollab-ci-macos-arm64" in workflow
    assert "tests/unit/test_issue_1037_agent_shell_os_sandbox.py" in workflow
    macos_job = workflow.split("  agent_shell_sandbox_macos:", 1)[1].split("\n  #", 1)[0]
    assert "|| 'macos-15-intel'" in macos_job
    assert "tests/unit/test_issue_1915_agent_shell_zsh_macos.py" in macos_job
    assert "bubblewrap" in workflow
    assert "zsh" in workflow


def test_desktop_release_smokes_the_packaged_runtime_with_agent_shell_sandbox():
    workflow = (ROOT / ".github/workflows/binaries.yml").read_text(encoding="utf-8")

    assert workflow.count("scripts/desktop_agent_shell_smoke.py") >= 2
    assert "desktop_agent_shell_smoke.py" in workflow


def test_platform_sandbox_tests_do_not_treat_launcher_failure_as_success():
    tests = (ROOT / "tests/unit/test_issue_1037_agent_shell_os_sandbox.py").read_text(
        encoding="utf-8"
    )

    assert "if not _assert_confined_or_failed_closed" not in tests
    for shell in ("bash", "zsh", "sh"):
        assert f'"{shell}"' in tests


def test_platform_review_policy_requires_evidence_for_changed_platforms():
    policy = (ROOT / "SOFTWARE_DEVELOPMENT_LIFECYCLE.md").read_text(encoding="utf-8")
    review_skill = (ROOT / "bundles/skills/code-review/SKILL.md").read_text(
        encoding="utf-8"
    )

    for instructions in (policy, review_skill):
        lowered = instructions.lower()
        assert "changed platform" in lowered
        assert "successful platform-specific required ci job" in lowered
        assert "exact reviewed head" in lowered
        assert "unverified" in lowered
