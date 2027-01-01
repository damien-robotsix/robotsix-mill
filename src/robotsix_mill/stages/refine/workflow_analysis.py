"""Doc-only and workflow-change analysis helpers for the refine stage.

Pure regex/parse helpers split out of ``helpers.py``: doc-only-change
detection, ops-shaped retrospect follow-up detection, operator-prerequisite
detection, cited sensitive-path matching, and workflow diff/YAML review
disposition.  ``helpers.py`` re-exports these symbols via ``__all__`` for
backward compatibility; new code should import from ``workflow_analysis``.
"""

from __future__ import annotations

import fnmatch
import re
from typing import Literal

import yaml

# -- doc-only change detection ------------------------------------------

# Regex that matches file paths in backtick-wrapped text.  More
# permissive than _triage.py's _PATH_RE (which requires a /) — we
# also accept root-level paths like ``README.md`` and ``CHANGELOG.md``
# because documentation tickets often mention root-level .md files.
_DOC_ONLY_PATH_RE = re.compile(r"`([^`]*\.[a-zA-Z]{1,10})`")

# Extensions that signal a code/config change (not doc-only).
_CODE_EXTENSIONS: frozenset[str] = frozenset({".py", ".ts", ".js", ".yaml", ".yml"})

# Terms that, when present in a draft title or body, indicate the
# change is NOT documentation-only — even when every backtick path
# looks like a .md file.  Used as a pre-check in _is_doc_only_change
# (and _is_doc_only_draft in _triage.py) to prevent false doc-only
# classification that would short-circuit refine for code tickets.
_NOT_DOC_ONLY_TERMS_RE = re.compile(
    r"\b(implement|refactor|migrate|deploy|pipeline|workflow|"
    r"mypy|ruff|lint|bandit|type:\s*ignore|"
    r"hotfix|rollback|revert)\b",
    re.IGNORECASE,
)


def _is_doc_only_change(draft: str, title: str = "") -> bool:
    """Return True if *draft* describes a documentation-only change.

    Considers a change doc-only when every file path extracted from the
    draft is a Markdown or docs path (``docs/**``, ``*.md``,
    ``CHANGELOG.md``) and no code/config file (``.py``, ``.ts``,
    ``.js``, ``.yaml``, ``.yml``) is mentioned.
    """
    text = f"{title}\n\n{draft}" if title else draft
    if _NOT_DOC_ONLY_TERMS_RE.search(text):
        return False
    paths = _DOC_ONLY_PATH_RE.findall(text)
    if not paths:
        return False

    for p in paths:
        # Fast rejection: any code extension → not doc-only.
        for ext in _CODE_EXTENSIONS:
            if p.endswith(ext):
                return False
        # Acceptable doc paths: docs/ tree or .md extension anywhere.
        if p.startswith("docs/") or p.endswith(".md"):
            continue
        # Anything else (no recognised doc pattern) → ambiguous, not doc-only.
        return False

    return True


# -- ops-shaped retrospect follow-up detection --------------------------

# Patterns that mark a draft as "ops-shaped": it asks to RUN something
# against a deployed service or a high-memory host, rather than describing
# a code change.  A retrospect follow-up matching one of these cannot be
# satisfied by a mill implement run (no network, ~1 GiB sandbox) and must
# be routed to a human/ops gate instead of auto-approved into implement.
# Marker list is intentionally small and extensible — no NLP generalisation.
_OPS_SHAPE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(POST|GET|PUT|PATCH|DELETE)\s+/api/", re.IGNORECASE),
    re.compile(r"\bdeployed service\b", re.IGNORECASE),
    re.compile(r"environment with adequate memory", re.IGNORECASE),
    re.compile(r"\bhigh-memory host\b", re.IGNORECASE),
)


def ops_shape_marker(text: str) -> str | None:
    """Return the matched substring of the first ops-shape pattern hit.

    Returns ``None`` when *text* contains no ops-shape marker.  Pure
    function — used by the refine triage gate to route ops-shaped
    retrospect follow-ups to a human gate instead of auto-implement.
    """
    for pattern in _OPS_SHAPE_PATTERNS:
        m = pattern.search(text)
        if m is not None:
            return m.group(0)
    return None


# -- operator-prerequisite detection ------------------------------------

# Markers that a draft needs an operator ACTION (a repo-settings toggle, a
# hosting control-panel change) or an operator-supplied FACT no agent can
# produce.  The mechanical fast-path must not auto-approve such a draft
# into implement — implement can only ASK_USER and block (live bb70: PVR
# toggle; a4e7: "Operator confirms the PHP version ... Do not guess it").
# Small, extensible list — no NLP generalisation.
_OPERATOR_PREREQ_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\boperator confirms\b", re.IGNORECASE),
    re.compile(r"\brepo(?:sitory)? owner\b", re.IGNORECASE),
    re.compile(r"\bdo not guess\b", re.IGNORECASE),
    re.compile(r"\bsettings\s*(?:→|->)", re.IGNORECASE),
    re.compile(r"\bin the [^\n]*\bcontrol panel\b", re.IGNORECASE),
    re.compile(r"\ba settings change, not a file change\b", re.IGNORECASE),
    re.compile(r"\bchecked in repo settings\b", re.IGNORECASE),
)


def operator_prerequisite_lines(text: str) -> list[str]:
    """Return the stripped lines of *text* carrying an operator-only marker.

    Empty when no line matches.  Pure function — used by the refine
    fast-path gate to route operator-prerequisite drafts to a human gate
    instead of auto-approving them into implement.
    """
    return [
        line.strip()
        for line in text.splitlines()
        if any(p.search(line) for p in _OPERATOR_PREREQ_PATTERNS)
    ]


_PATH_TOKEN_RE = re.compile(r"[\w.*/\-]+")


def cited_sensitive_paths(text: str, globs: list[str]) -> list[tuple[str, str]]:
    """Return ``(path, glob)`` pairs for path tokens in *text* matching *globs*.

    Uses the same ``fnmatch`` semantics as the merge gate's
    sensitive-path check over ``auto_merge_sensitive_globs``.
    """
    hits: list[tuple[str, str]] = []
    for raw in _PATH_TOKEN_RE.findall(text or ""):
        token = raw.rstrip(".,;:")
        if not token or any(token == p for p, _ in hits):
            continue
        for pattern in globs:
            if fnmatch.fnmatch(token, pattern):
                hits.append((token, pattern))
                break
    return hits


# ---------------------------------------------------------------------------
# content-aware workflow-change gate (sensitive-path blanket exception)
# ---------------------------------------------------------------------------

# The blanket ".github/workflows/** ⇒ human approval" rule (cited over
# ``auto_merge_sensitive_globs``) stalls routine additive CI changes —
# matrix/version bumps, dependabot blocks, test relocations, reusable-SHA
# pins — that are reversible and non-pipeline-destructive.  Workflow
# citations are therefore classified by the CHANGE's content instead of
# the glob alone: destructive constructs still fail closed to human
# approval; additive/config-only changes are auto-approved.  Non-workflow
# sensitive globs (secrets, .env) always fail closed.  Small, extensible
# regex lists — no NLP generalisation (same philosophy as
# _OPERATOR_PREREQ_PATTERNS).
_WORKFLOW_SENSITIVE_GLOB = ".github/workflows/**"

# Destructive constructs — any hit ⇒ human approval.  Deliberately does
# NOT include a bare "job" marker: replacing a hand-rolled job with a
# shared reusable keeps the same check context and is additive (live
# robotsix-ui #456f), and the word alone is too noisy on prose specs.
_WF_DESTRUCTIVE_RE: tuple[re.Pattern[str], ...] = (
    # permissions: / GITHUB_TOKEN / OIDC / workflow permissions scope
    re.compile(r"permissions\s*:", re.IGNORECASE),
    re.compile(r"\bGITHUB_TOKEN\b", re.IGNORECASE),
    re.compile(r"\bid-token\s*:\s*write", re.IGNORECASE),
    re.compile(r"\bworkflow\s*permissions\b", re.IGNORECASE),
    # secrets referenced (added/removed) by the change
    re.compile(r"\bsecrets?(\s*[:.]|\b)", re.IGNORECASE),
    # required status checks / branch protection / merge gates
    re.compile(
        r"\brequired[_ -]?status[_ -]?checks?\b|\bbranch protection\b|"
        r"\bmerge (queue|gate)\b|\brequired[_ -]?checks?\b",
        re.IGNORECASE,
    ),
    # deploy / release / environment targets
    re.compile(
        r"\benvironment\s*:\s*\S|docker push|helm\b|kubectl\b|terraform\b|"
        r"npm publish|\bssh\b|aws\s|gcloud\s|\baz\s",
        re.IGNORECASE,
    ),
    re.compile(r"\bdeploy\b|\brelease\b", re.IGNORECASE),
    # reusable-workflow call REMOVED (diff '-' line or prose removal)
    re.compile(r"^\s*-\s*uses:\s*\S*\.github/workflows", re.IGNORECASE | re.MULTILINE),
    re.compile(
        r"\bremov\w*[^\n]*\breusable\b|\bdelet\w*[^\n]*\breusable\b|"
        r"\bdrop\b[^\n]*\breusable\b|\bstop\b[^\n]*\breusable\b",
        re.IGNORECASE,
    ),
)

# Additive/config-only constructs — confirmation that a workflow change is
# APPROVE-safe (matrix/version bumps, dependabot config, test relocations,
# lint/ignore tables, reusable-SHA pins / reusable adoption).
_WF_ADDITIVE_RE: tuple[re.Pattern[str], ...] = (
    # dependabot ecosystem/group/ignore blocks
    re.compile(r"\bdependabot\b|\becosystem\s*:|\bversion-update\b", re.IGNORECASE),
    # version pins / matrix entry bumps
    re.compile(r"\b[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*-version\s*:", re.IGNORECASE),
    re.compile(r"\bmatrix\b", re.IGNORECASE),
    re.compile(r"\b\d+\.\d+\s*(?:→|->)\s*\d+\.\d+\b", re.IGNORECASE),
    re.compile(r"\bbump\w*[^\n]*\b(version|python|node|matrix)\b", re.IGNORECASE),
    # test relocation
    re.compile(
        r"\brelocat\w*\b|\bmov\w*\b[^\n]*\btest\b|\btest\b[^\n]*\bmov\w*\b",
        re.IGNORECASE,
    ),
    # lint / ignore config tables
    re.compile(
        r"\.prettierignore|extend-select|\[tool\.ruff\]|lint[_ -]?table",
        re.IGNORECASE,
    ),
    # reusable-workflow SHA pin or adoption (adding a shared call)
    re.compile(r"\buses:\s*\S*@[0-9a-f]{40}\b", re.IGNORECASE),
    re.compile(
        r"\bpin(?:ned|ning)?\b[^\n]*\bsha\b|\bsha\b[^\n]*\bpin(?:ned|ning)?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\breplac\w*\b[^\n]*\bwith\b[^\n]*\breusable\b|\bmigrat\w*\b[^\n]*\breusable\b|"
        r"\badopt\w*\b[^\n]*\breusable\b|\buse\b[^\n]*\bshared\b[^\n]*\breusable\b",
        re.IGNORECASE,
    ),
    re.compile(r"^\s*\+\s*uses:\s*\S*\.github/workflows", re.IGNORECASE | re.MULTILINE),
    # ci_fix deterministic link-flake remediation: a per-URL ``--exclude``
    # appended to the linkcheck job's existing exclusion list (e.g.
    # ``--exclude '^https://www\.rfc-editor\.org/rfc/rfc9110$'``).  Additive —
    # adds one URL to a deny list; never touches permissions/secrets/required
    # checks.  Destructive constructs still fail closed because the
    # destructive patterns are matched first.
    re.compile(
        r"""(?:^|\s+)--exclude\s+['"]?\^?https?://\S+""",
        re.IGNORECASE,
    ),
)


def _workflow_changed_lines(text: str) -> str:
    """Restrict a workflow *diff* to its added/removed lines.

    ``git diff`` hunks interleave changed ``+``/``-`` lines with unchanged
    context lines; matching keyword regexes against the whole hunk reads
    the unchanged surroundings as part of the change.  A ``permissions:``
    line three lines below an added ``with:`` input then flags a purely
    additive config enable as destructive (live robotsix-memory ticket
    20261121T235956Z, "enable the shared docker lint").  Only ``+``/``-``
    lines describe the change itself, so diff input is reduced to them
    (the prefix is preserved so the anchored ``uses:`` patterns above
    still match at line start).  Prose input carries no diff hunk markers
    and is returned unchanged.
    """
    if not any(
        line.startswith(("@@ ", "diff --git ")) for line in (text or "").splitlines()
    ):
        return text or ""
    return "\n".join(
        line
        for line in (text or "").splitlines()
        if line.startswith(("+", "-")) and not line.startswith(("+++ ", "--- "))
    )


def _with_block_input_line(line: str) -> bool:
    """True iff *line* is an added/removed indented ``key: value`` entry.

    A plain mapping entry (e.g. an input passed to a reusable workflow's
    ``with:`` block) rather than a structural workflow line (``uses:``,
    ``with:``, ``permissions:``, ``on:``, ``environment:``, job names,
    ``steps:`` items) that the sensitive-path gate keeps in human
    approval scope.
    """
    body = line[1:] if line[:1] in "+-" else line
    return bool(re.match(r"^[ \t]+[\w./-]+:\s*\S", body))


def _inside_unchanged_with(hunk: list[str], line: str) -> bool:
    """True iff *line*'s nearest shallower container in *hunk* is an
    unchanged ``with:`` block.

    The entry therefore sits inside a reusable-workflow ``with:`` that the
    diff did not itself add or remove — the ``uses:`` ref/SHA, the job's
    ``permissions:`` block, the top-level ``on:`` triggers and the job
    structure are all untouched by construction.
    """
    content = line[1:]
    indent = len(content) - len(content.lstrip(" \t"))
    for prev in reversed(hunk[:-1]):
        body = prev[1:] if prev[:1] in "+-" else prev
        if len(body) - len(body.lstrip(" \t")) >= indent:
            continue  # same or deeper nesting — keep walking up
        return prev.startswith(" ") and body.strip() == "with:"
    return False


def _is_with_block_config_edit(text: str) -> bool:
    """True iff every changed line of the workflow *diff* is a ``key:
    value`` input inside an unchanged ``with:`` block of an existing
    ``uses:`` reusable-workflow call.

    Adding or removing such inputs (e.g. ``dockerfiles: Dockerfile``,
    ``upload-sarif: true``, a matrix/version entry) enables or disables an
    already-shipped input on an existing call without touching the
    ``uses:`` ref, the job's ``permissions:`` scope, the ``on:`` triggers
    or job structure — the exact additive config-enable work the blanket
    workflow glob was stalling in human approval (live robotsix-memory
    ticket 20261121T235956Z).
    """
    hunk: list[str] = []  # context + changed lines of the current hunk
    saw_change = False
    for line in (text or "").splitlines():
        if line.startswith("@@ "):
            hunk = []
            continue
        if line.startswith(("diff --git ", "index ", "--- ", "+++ ")):
            continue
        hunk.append(line)
        if not line.startswith(("+", "-")):
            continue
        saw_change = True
        if not _with_block_input_line(line) or not _inside_unchanged_with(hunk, line):
            return False
    return saw_change


def _is_string_literal_pin_line(line: str) -> bool:
    """True iff *line* is an added/removed ``version: "..."`` string-literal
    pin, a ``-version: "..."`` matrix pin, or a pre-commit ``rev: <sha>`` pin.

    Deterministic counterpart to the fuzzy ``_WF_ADDITIVE_RE`` keyword
    regexes: proves the changed line touches ONLY a version/rev string
    literal (e.g. a lint-matrix ``version: "0.11.0"`` → ``"0.12.0"``
    bump), so no workflow logic, secret, permission, runner selection or
    step structure is touched.
    """
    body = line[1:] if line[:1] in "+-" else line
    body = body.strip()
    if not body:
        return True
    m = re.match(
        r"^(version|-?[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*-version|rev)\s*:\s*(.*)$",
        body,
    )
    if not m:
        return False
    key, value = m.group(1), m.group(2).strip()
    if key == "rev":
        # pre-commit rev pin — a single scalar token (a pinned SHA, or a
        # tag being replaced by one).  The ``rev:`` key is a pin by
        # identity; only its scalar value changes.
        return bool(re.fullmatch(r"['\"]?\S+['\"]?", value))
    # version pin — must be a quoted string literal (config-only bump)
    return bool(re.fullmatch(r"['\"][^'\"]*['\"]", value))


def _workflow_diff_is_version_pin_only(text: str) -> bool:
    """True iff EVERY changed line of the workflow *diff* is a
    string-literal version/rev pin (see ``_is_string_literal_pin_line``).

    This is the deterministic merge-content-gate proof for config-only
    version bumps: when the only added/removed lines are
    ``version: "..."`` / ``rev: <sha>`` pins, the change cannot alter
    workflow logic, secrets, permissions, runner selection or step
    structure — it is provably additive regardless of the fuzzy keyword
    regex result.  Non-diff prose input never matches (its lines are not
    pin lines) and falls through unchanged.
    """
    changed = _workflow_changed_lines(text)
    saw_pin = False
    for line in (changed or "").splitlines():
        if not line.strip():
            continue
        saw_pin = True
        if not _is_string_literal_pin_line(line):
            return False
    return saw_pin


def workflow_change_review_kind(
    text: str,
) -> Literal["destructive", "additive", "ambiguous"]:
    """Classify a workflow *change* text (diff hunks or prose description).

    Returns ``"destructive"`` when any destructive construct is present
    (token/permission scope, secrets, required checks, deploy/release
    targets, reusable-workflow removal) — human approval required.
    Returns ``"additive"`` when no destructive construct is present but at
    least one additive/config-only construct is (dependabot block,
    version/matrix bump, test relocation, lint/ignore table, reusable-SHA
    pin or reusable adoption, with-block input on an existing reusable
    call) — safe to auto-approve.  Returns ``"ambiguous"`` otherwise —
    the caller fails closed.  For git-diff input only the added/removed
    lines are classified, never the unchanged context.
    """
    changed = _workflow_changed_lines(text)
    for pattern in _WF_DESTRUCTIVE_RE:
        if pattern.search(changed):
            return "destructive"
    if _is_with_block_config_edit(text):
        return "additive"
    for pattern in _WF_ADDITIVE_RE:
        if pattern.search(changed):
            return "additive"
    if _workflow_diff_is_version_pin_only(text):
        return "additive"
    return "ambiguous"


WorkflowDisposition = Literal["approve", "fail_closed", "none"]


def workflow_sensitive_disposition(
    sensitive: list[tuple[str, str]], change_text: str
) -> tuple[WorkflowDisposition, str]:
    """Content-aware disposition for cited sensitive paths.

    *sensitive* is the ``(path, glob)`` list from ``cited_sensitive_paths``
    and *change_text* the spec/draft/diff describing the change.

    Returns ``("approve", reason)`` when EVERY cited path matches the
    workflow glob AND the change is classified additive/config-only.
    Returns ``("fail_closed", reason)`` when a cited path is non-workflow
    sensitive (secrets, .env) or the workflow change is destructive or
    ambiguous.  Returns ``("none", "")`` when *sensitive* is empty.
    """
    if not sensitive:
        return "none", ""
    non_workflow = [(p, g) for p, g in sensitive if g != _WORKFLOW_SENSITIVE_GLOB]
    if non_workflow:
        p, g = non_workflow[0]
        return "fail_closed", f"non-workflow sensitive path {p!r} (glob {g!r})"
    kind = workflow_change_review_kind(change_text)
    if kind == "destructive":
        return "fail_closed", "destructive workflow change"
    if kind == "ambiguous":
        return "fail_closed", "workflow change not proven additive/config-only"
    return "approve", "additive/config-only workflow change"


def _yaml_is_purely_additive(before: object, after: object) -> bool:
    """True when ``after`` differs from ``before`` only by additions.

    New mapping keys and new sequence items (inserted anywhere) are
    allowed; existing keys/items must be unchanged or themselves purely
    additive.  A scalar change, a removal, or a container-type change is
    NOT purely additive — the caller fails closed so no existing gate is
    weakened (a loosened ``run:``/``if:``/timeout, a deleted step/job).
    """
    if before is None:
        return True  # brand-new key / sequence item / file
    if after is None:
        return False  # removal
    if isinstance(before, dict):
        if not isinstance(after, dict):
            return False  # mapping → scalar/list is a type change
        for key, bval in before.items():
            if key not in after:
                return False
            if not _yaml_is_purely_additive(bval, after[key]):
                return False
        return True  # extra keys in ``after`` are additions
    if isinstance(before, list):
        if not isinstance(after, list):
            return False
        return _sequence_is_purely_additive(before, after)
    return before == after  # scalar values must be unchanged


def _sequence_is_purely_additive(before: list[object], after: list[object]) -> bool:
    """True when ``after`` is ``before`` with only insertions — no item
    removed or modified.
    """
    it = iter(after)
    for b in before:
        for a in it:
            if _yaml_is_purely_additive(b, a):
                break
        else:
            return False  # ``b`` not found in the remaining tail
    return True


def workflow_diff_structural_kind(
    before_yaml: str, after_yaml: str
) -> Literal["additive", "ambiguous", "destructive"]:
    """Structural workflow-YAML classification of one changed file.

    Parses the before/after content of a single ``.github/workflows/**``
    file and verifies the change is PURELY ADDITIVE / CONFIG-ONLY: the
    new version differs from the old only by added map keys and added
    sequence items (a new step/job, a new template-group entry, ...).

    Returns ``"additive"`` when proven.  Returns ``"destructive"`` when
    the file itself was removed (an existing check gone).  Returns
    ``"ambiguous"`` when either side fails to parse or an existing value
    was modified/removed — the caller fails closed.

    This catches the additive CI-hardening cases the keyword regex in
    ``workflow_change_review_kind`` cannot see (it matches version/matrix/
    SHA-pin prose, not "added a coverage-floor step" or "extended a
    template-group list").
    """
    if after_yaml.strip() == "":
        if before_yaml.strip() == "":
            return "ambiguous"
        return "destructive"
    try:
        before = yaml.safe_load(before_yaml) if before_yaml.strip() else None
        after = yaml.safe_load(after_yaml)
    except yaml.YAMLError:
        return "ambiguous"
    if _yaml_is_purely_additive(before, after):
        return "additive"
    return "ambiguous"
