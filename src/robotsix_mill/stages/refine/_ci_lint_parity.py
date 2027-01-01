"""Deterministic detector for a false-positive CI-lint-parity verdict.

The pre-refine classifier (a single-LLM gate) occasionally flags a
*parity-restoring* version bump as a standards violation on a false
premise (e.g. *"the total absence of a version parity check is the
violation … it merely changes a version number"*).  That premise is wrong
when the target repo already ships ``scripts/verify_tool_parity.py``,
whose ``CI_NAME_TO_TOOL`` and ``HOOK_TO_TOOL`` dicts map the tool
end-to-end.  This module detects that situation deterministically (no LLM
calls) so the false verdict can be cleared instead of parking the draft in
``HUMAN_ISSUE_APPROVAL``.

Everything here is fail-closed: any doubt (missing script, unparseable
dicts, no tool overlap with the draft) returns ``False`` and the original
park behaviour is kept.
"""

from __future__ import annotations

import re
from pathlib import Path

# Phrase detector for the rejection class.  Deliberately narrow — it must
# NOT clear verdicts about other standards (e.g. "publish to npm").
_NO_PARITY_MECHANISM_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"no version parity check",
        r"no parity check",
        r"no parity mechanism",
        r"absence of a version parity check",
        r"does not add a parity",
        r"merely changes a version",
        r"mere version change",
    )
)


def _no_parity_mechanism_claim(reason: str) -> bool:
    """True iff ``reason`` claims a missing version-parity mechanism."""
    return any(p.search(reason) for p in _NO_PARITY_MECHANISM_PATTERNS)


def _dict_literal_tokens(script_text: str, name: str) -> set[str]:
    """String-literal tokens inside the ``name = { … }`` dict literal.

    Locates the ``name = {`` assignment in the script source (the dicts
    span multiple lines) and extracts every single- or double-quoted
    string literal in the body.  Returns the empty set when the literal is
    not found or cannot be parsed.
    """
    marker = f"{name} = {{"
    start = script_text.find(marker)
    if start < 0:
        return set()
    body_start = start + len(marker)

    # Walk forward tracking brace depth so a nested dict or a trailing
    # ``}`` after the literal does not mis-terminate the body.  String
    # literals are skipped wholesale so braces inside them don't count.
    depth = 1
    i = body_start
    n = len(script_text)
    while i < n and depth:
        ch = script_text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif ch in "'\"":
            quote = ch
            i += 1
            while i < n and script_text[i] != quote:
                if script_text[i] == "\\":
                    i += 1
                i += 1
            i += 1  # skip closing quote (or run past end)
            continue
        i += 1
    if depth:
        return set()  # unterminated literal

    body = script_text[body_start:i]
    matches = re.findall(r"'([^']*)'|\"([^\"]*)\"", body)
    return {a or b for a, b in matches}


def _covered_tools(script_text: str) -> set[str]:
    """Tool ids mapped end-to-end by the parity script.

    The intersection of the ``CI_NAME_TO_TOOL`` and ``HOOK_TO_TOOL``
    dict-literal token sets.  Presence in both mappings is the decisive
    coverage signal, since ``main()`` compares the two dicts generically.
    """
    return _dict_literal_tokens(script_text, "CI_NAME_TO_TOOL") & _dict_literal_tokens(
        script_text, "HOOK_TO_TOOL"
    )


def ci_lint_parity_restores_existing_check(
    repo_dir: Path | None, draft: str, reason: str
) -> bool:
    """True iff the verdict is a CI-lint-parity false positive (clear it).

    Requires ALL of: (1) the reason matches the missing-parity phrase set,
    (2) ``repo_dir/scripts/verify_tool_parity.py`` exists, (3) its dicts
    parse to a non-empty covered-tool set, and (4) at least one covered
    tool token appears in ``draft`` (case-insensitive).  Any failure
    returns ``False`` → keep the original park behaviour.
    """
    if not _no_parity_mechanism_claim(reason):
        return False
    if repo_dir is None:
        return False
    script_path = repo_dir / "scripts" / "verify_tool_parity.py"
    if not script_path.exists():
        return False
    try:
        script_text = script_path.read_text(encoding="utf-8")
    except OSError:
        return False
    covered = _covered_tools(script_text)
    if not covered:
        return False
    draft_lower = draft.lower()
    return any(token.lower() in draft_lower for token in covered)
