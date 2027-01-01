"""Unit tests for the deterministic CI-lint-parity false-positive detector.

Covers ``robotsix_mill.stages.refine._ci_lint_parity``: the phrase
detector, the dict-literal parser, the covered-tool intersection, and the
single entry point ``ci_lint_parity_restores_existing_check``.
"""

from __future__ import annotations

from pathlib import Path

from robotsix_mill.stages.refine._ci_lint_parity import (
    _covered_tools,
    _dict_literal_tokens,
    _no_parity_mechanism_claim,
    ci_lint_parity_restores_existing_check,
)

# Mirrors the real robotsix-mill-ros2 script: Docker Lint -> hadolint is
# mapped end-to-end (CI_NAME_TO_TOOL + HOOK_TO_TOOL); `reuse` is absent
# from both dicts.
_FIXTURE = """\
CI_NAME_TO_TOOL = {
    "Docker Lint": "hadolint",
}

HOOK_TO_TOOL = {
    "hadolint": "hadolint",
}

def main() -> None:
    for ci_name, tool in CI_NAME_TO_TOOL.items():
        hook = HOOK_TO_TOOL[tool]
        assert hook, ci_name
"""


# --- _no_parity_mechanism_claim -----------------------------------------


def test_no_parity_mechanism_claim_matches_phrase_set():
    matching = (
        "the total absence of a version parity check is the violation",
        "no version parity check exists for this tool",
        "no parity check guards the docker lint version",
        "no parity mechanism is present",
        "absence of a version parity check is the problem",
        "the change does not add a parity mechanism",
        "it merely changes a version number",
        "a mere version change is not a real fix",
    )
    for reason in matching:
        assert _no_parity_mechanism_claim(reason) is True, reason


def test_no_parity_mechanism_claim_rejects_other_standards():
    for reason in (
        "asks to publish to npm; the standard mandates no registry publish step",
        "the draft would remove the license header",
        "the change drops the required linter gate",
    ):
        assert _no_parity_mechanism_claim(reason) is False, reason


# --- _dict_literal_tokens ------------------------------------------------


def test_dict_literal_tokens_extracts_quoted_strings():
    tokens = _dict_literal_tokens(_FIXTURE, "CI_NAME_TO_TOOL")
    assert tokens == {"Docker Lint", "hadolint"}

    hook_tokens = _dict_literal_tokens(_FIXTURE, "HOOK_TO_TOOL")
    assert hook_tokens == {"hadolint"}


def test_dict_literal_tokens_absent_name_returns_empty():
    assert _dict_literal_tokens(_FIXTURE, "NOT_PRESENT") == set()


def test_dict_literal_tokens_unterminated_literal_returns_empty():
    text = 'CI_NAME_TO_TOOL = {\n    "Docker Lint": "hadolint",\n'
    assert _dict_literal_tokens(text, "CI_NAME_TO_TOOL") == set()


def test_dict_literal_tokens_ignores_braces_inside_strings():
    text = 'CI_NAME_TO_TOOL = {\n    "weird {brace} key": "hadolint",\n}\n'
    assert _dict_literal_tokens(text, "CI_NAME_TO_TOOL") == {
        "weird {brace} key",
        "hadolint",
    }


# --- _covered_tools ------------------------------------------------------


def test_covered_tools_intersection():
    assert _covered_tools(_FIXTURE) == {"hadolint"}


def test_covered_tools_empty_when_dicts_absent():
    assert _covered_tools("def main():\n    pass\n") == set()


# --- ci_lint_parity_restores_existing_check ------------------------------


def _write_fixture(repo_dir: Path) -> None:
    scripts = repo_dir / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "verify_tool_parity.py").write_text(_FIXTURE, encoding="utf-8")


def test_parity_restores_clears_when_tool_covered(tmp_path):
    _write_fixture(tmp_path)
    draft = "bump ci.yaml Docker Lint hadolint version to 2.17.0"
    reason = "no version parity check is the violation; it merely changes a version"
    assert ci_lint_parity_restores_existing_check(tmp_path, draft, reason) is True


def test_parity_restores_case_insensitive_tool_match(tmp_path):
    _write_fixture(tmp_path)
    draft = "bump HADOLINT to 2.17.0"
    assert (
        ci_lint_parity_restores_existing_check(tmp_path, draft, "no parity check")
        is True
    )


def test_parity_restores_false_for_non_parity_reason(tmp_path):
    _write_fixture(tmp_path)
    draft = "bump ci.yaml Docker Lint hadolint version to 2.17.0"
    reason = "asks to publish to npm; the standard mandates no registry publish step"
    assert ci_lint_parity_restores_existing_check(tmp_path, draft, reason) is False


def test_parity_restores_false_when_repo_dir_none(tmp_path):
    _write_fixture(tmp_path)
    draft = "bump ci.yaml Docker Lint hadolint version to 2.17.0"
    assert (
        ci_lint_parity_restores_existing_check(None, draft, "no parity check") is False
    )


def test_parity_restores_false_when_script_missing(tmp_path):
    # No scripts/verify_tool_parity.py written.
    draft = "bump ci.yaml Docker Lint hadolint version to 2.17.0"
    assert (
        ci_lint_parity_restores_existing_check(tmp_path, draft, "no parity check")
        is False
    )


def test_parity_restores_false_when_script_unparseable(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "verify_tool_parity.py").write_text(
        "def main():\n    pass\n", encoding="utf-8"
    )
    draft = "bump ci.yaml Docker Lint hadolint version to 2.17.0"
    assert (
        ci_lint_parity_restores_existing_check(tmp_path, draft, "no parity check")
        is False
    )


def test_parity_restores_false_when_tool_unmapped(tmp_path):
    _write_fixture(tmp_path)
    # `reuse` is absent from both dicts in the fixture.
    draft = "bump ci.yaml reuse version to 1.2.0"
    assert (
        ci_lint_parity_restores_existing_check(tmp_path, draft, "no parity check")
        is False
    )
