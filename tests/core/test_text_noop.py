"""Shared no-op detector used by retrospect + report_issue."""

import pytest

from robotsix_mill.core.text_noop import (
    CODE_CHANGE_MANDATE_PHRASES,
    COMPLETION_ANNOUNCEMENT_MARKERS,
    NOOP_MARKERS,
    PLACEHOLDER_BODY_PHRASES,
    PLACEHOLDER_TITLE_TOKENS,
    degenerate_body_reason,
    is_completion_announcement,
    is_degenerate_body,
    is_noop_report,
    is_placeholder_ticket,
    spec_demands_code_change,
)


@pytest.mark.parametrize("marker", NOOP_MARKERS)
def test_each_marker_detected(marker):
    # Embed the marker in a realistic title (not the bare marker).
    assert is_noop_report(f"Retrospect: {marker} for this ticket")


@pytest.mark.parametrize("title", ["", "   ", None])
def test_empty_is_noop(title):
    assert is_noop_report(title)


@pytest.mark.parametrize(
    "title",
    [
        "No notable issues - clean run",
        "Clean ticket, no issues to flag",
        "Nothing to report",
        "ALL GOOD — nothing notable",  # case-insensitive
    ],
)
def test_realistic_noop_titles(title):
    assert is_noop_report(title)


@pytest.mark.parametrize(
    "title",
    [
        "Cut retry tokens",
        "Cap transient retries at 2 in agents/retry.py",
        "Fix tz-naive datetime comparison in refine",
        "Add Trivy scan to docker-publish",
    ],
)
def test_genuine_titles_not_flagged(title):
    assert not is_noop_report(title)


# -- is_completion_announcement tests ----------------------------------------


@pytest.mark.parametrize("marker", COMPLETION_ANNOUNCEMENT_MARKERS)
def test_completion_announcement_each_marker_detected(marker):
    assert is_completion_announcement(f"{marker} — some context")
    assert is_completion_announcement(marker.upper())


@pytest.mark.parametrize(
    "title",
    [
        "spec produced — refine stage complete",
        "Refine complete: cap rebase-agent retries at 3",
        "Refinement complete — returning result",
    ],
)
def test_completion_announcement_realistic_titles(title):
    assert is_completion_announcement(title)


@pytest.mark.parametrize("title", ["", "   ", None])
def test_completion_announcement_empty_is_false(title):
    assert not is_completion_announcement(title)


@pytest.mark.parametrize(
    "title",
    [
        "Cut retry tokens",
        "Fix tz-naive datetime comparison in refine",
        "Add Trivy scan to docker-publish",
        "No notable issues - clean run",  # noop, not completion-announcement
    ],
)
def test_completion_announcement_genuine_titles_not_flagged(title):
    assert not is_completion_announcement(title)


# -- degenerate_body_reason / is_degenerate_body ----------------------------


@pytest.mark.parametrize("text", ["", "   ", None])
def test_degenerate_empty(text):
    assert is_degenerate_body(text)
    assert degenerate_body_reason(text) == "body is empty"


def test_degenerate_punctuation_only():
    assert is_degenerate_body("...")
    assert degenerate_body_reason("...") == "body is only punctuation"
    assert is_degenerate_body("!@#$%")
    assert degenerate_body_reason("!@#$%") == "body is only punctuation"


@pytest.mark.parametrize(
    "text",
    [
        "tbd",
        "TBD",
        "todo",
        "see above",
        "See the spec above.",
        "refer to spec",
        "as above",
    ],
)
def test_degenerate_placeholder_phrases(text):
    assert is_degenerate_body(text)
    reason = degenerate_body_reason(text)
    assert reason is not None
    assert "placeholder phrase" in reason


def test_non_degenerate_prescriptive_draft():
    """A prescriptive draft with git mv commands is NOT degenerate."""
    draft = (
        "Reorganize module core:\n\n"
        "```bash\ngit mv tests/test_foo.py tests/core/test_foo.py\n"
        "git mv tests/test_bar.py tests/core/test_bar.py\n```\n\n"
        "Update `docs/modules.yaml` globs from `tests/test_*.py` "
        "to `tests/core/test_*.py`."
    )
    assert not is_degenerate_body(draft)
    assert degenerate_body_reason(draft) is None


def test_non_degenerate_draft_over_120_chars():
    """Any body over 120 chars is never degenerate, even with placeholder words."""
    body = "see above " * 15  # >120 chars, contains "see above"
    assert not is_degenerate_body(body)
    assert degenerate_body_reason(body) is None


def test_degenerate_short_placeholder():
    """A short body with 'tbd' IS degenerate."""
    assert is_degenerate_body("tbd")
    reason = degenerate_body_reason("tbd")
    assert "tbd" in reason


def test_degenerate_short_normalized_matches():
    """Normalisation catches punctuation-separated placeholders."""
    assert is_degenerate_body("see-above")
    reason = degenerate_body_reason("see-above")
    assert reason is not None
    assert "placeholder phrase" in reason


@pytest.mark.parametrize(
    "text",
    [
        "**Reported by the `ci_fix` agent** (category: other)",
        "**Reported by the `implement` agent** (category: workflow-improvement)",
        "**Reported by an agent** (category: error)",
        "**Reported by the `ci_fix` agent** (category: missing-input)\n",
        "  **Reported by the `ci_fix` agent** (category: other)  ",
    ],
)
def test_degenerate_header_only_body(text):
    """A body that is ONLY the report_issue provenance header is degenerate.

    Root cause 2 of the bare-placeholder ticket: refine's placeholder
    detector must give a deterministic off-ramp to a draft whose body is
    just ``**Reported by the `ci_fix` agent** (category: other)`` — it is
    ~50 chars of real words, so the length/punctuation heuristics alone
    never catch it.
    """
    assert is_degenerate_body(text)
    assert degenerate_body_reason(text) == "body is only the report provenance header"


@pytest.mark.parametrize(
    "text",
    [
        (
            "**Reported by the `ci_fix` agent** (category: other)\n\n"
            "Run 18012345678 failed in the docs build."
        ),
        (
            "**Reported by an agent** (category: error)\n\n"
            "Commit 651eb1c broke the npm audit gate."
        ),
        (
            "**Reported by the `implement` agent** (category: workflow-improvement)\n\n"
            "Add a retry input so transient registry failures are retried."
        ),
    ],
)
def test_non_degenerate_header_with_content(text):
    """A provenance header followed by real content is NOT degenerate.

    The common case: report_issue stamps the header onto a real report.
    Only a body that is the header AND nothing else should be a no-op.
    """
    assert not is_degenerate_body(text)
    assert degenerate_body_reason(text) is None


def test_every_placeholder_phrase_is_tested():
    """Smoke-test: every PLACEHOLDER_BODY_PHRASES entry is caught."""
    for phrase in PLACEHOLDER_BODY_PHRASES:
        assert is_degenerate_body(phrase), f"phrase {phrase!r} not caught"
        reason = degenerate_body_reason(phrase)
        assert reason is not None
        assert phrase in reason


# -- spec_demands_code_change ------------------------------------------------


@pytest.mark.parametrize("phrase", CODE_CHANGE_MANDATE_PHRASES)
def test_each_code_change_mandate_phrase_detected(phrase):
    """Every CODE_CHANGE_MANDATE_PHRASES entry is detected."""
    assert spec_demands_code_change(
        f"## Acceptance criteria\n\nThe implementation {phrase}."
    ), f"phrase {phrase!r} not detected"


@pytest.mark.parametrize(
    "text",
    [
        "The agent must investigate the failure.",
        "Document the findings in a comment.",
        "This ticket is information-only.",
        "No code changes are required.",
        "The existing logic already handles this.",
        "Remove dead code from helpers.py.",
    ],
)
def test_non_mandate_text_not_flagged(text):
    """Text without a mandate phrase must NOT be flagged."""
    assert not spec_demands_code_change(text), f"text {text!r} wrongly flagged"


def test_spec_demands_code_change_empty_or_none():
    assert not spec_demands_code_change("")
    assert not spec_demands_code_change(None)


# -- is_placeholder_ticket ---------------------------------------------------


@pytest.mark.parametrize("token", sorted(PLACEHOLDER_TITLE_TOKENS))
def test_every_placeholder_title_token_flagged(token):
    """Every enumerated throwaway token is caught as a bare title."""
    assert is_placeholder_ticket(token)
    # Case- and punctuation-insensitive: "no op" -> "no-op", "NOOP".
    assert is_placeholder_ticket(token.upper())


@pytest.mark.parametrize("title", ["", "   ", None])
def test_placeholder_empty_title_is_placeholder(title):
    assert is_placeholder_ticket(title)


@pytest.mark.parametrize(
    ("title", "body"),
    [
        # Real data shape of the leaked junk tickets.
        ("noop", "disregard placeholder"),
        ("dummy", ""),
        ("no-op", None),
        ("  Placeholder  ", ""),
        ("TMP", "x"),
    ],
)
def test_placeholder_real_shapes(title, body):
    assert is_placeholder_ticket(title, body)


def test_placeholder_token_prefix_with_degenerate_body():
    """A throwaway-leading title plus an empty/placeholder body is caught."""
    assert is_placeholder_ticket("dummy ticket for the flow", "tbd")
    assert is_placeholder_ticket("test run", "")


@pytest.mark.parametrize(
    "title",
    [
        # The four spec-less drafts the implement agent emitted on
        # 2026-12-17 (robotsix-linkedin); each body was only the
        # report provenance header with no file/symbol/criterion.
        "done",
        "skip",
        "draft-error-resolve",
        "skip-ignore-accidental-drafts",
    ],
)
def test_placeholder_verb_title_with_degenerate_body(title):
    """A bare placeholder-verb title paired with a degenerate body is caught."""
    for body in ("", "**Reported by the `implement` agent** (category: other)"):
        assert is_placeholder_ticket(title, body)


@pytest.mark.parametrize(
    "title",
    [
        "done",
        "skip",
        "draft",
        "draft-error-resolve",
    ],
)
def test_placeholder_verb_title_with_real_body_not_flagged(title):
    """A placeholder verb with a real, actionable body is NOT a no-op."""
    assert not is_placeholder_ticket(
        title, "Cap transient retries at 2 in agents/retry.py."
    )


@pytest.mark.parametrize(
    "title",
    [
        "Fix flaky test in refine",
        "Add tests for the ingest dedup path",
        "Test coverage for placeholder detection",
        "Cut retry tokens",
        "Foobar parser rejects empty input",
    ],
)
def test_genuine_titles_not_placeholders(title):
    """Real titles that merely contain a throwaway word survive."""
    assert not is_placeholder_ticket(title, "a real, actionable description here")
