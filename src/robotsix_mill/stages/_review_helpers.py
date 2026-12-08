"""Stateless review helpers — extracted from review.py.

These 16 pure helper functions are stateless and operate solely on their
arguments.  The :class:`_DiffMeta` dataclass and :class:`ReviewStage`
orchestrator remain in :mod:`robotsix_mill.stages.review`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shlex
import subprocess
import tempfile
from pathlib import Path

from ..agents.reviewing import ReviewAsk, ReviewVerdict
from ..core.models import Comment, Ticket
from ..core.states import ASK_USER_MARKER, State
from ..core.workspace import Workspace
from ..scm.vcs import git_ops
from .base import Outcome, StageContext
from .refine.helpers import verify_claim

log = logging.getLogger("robotsix_mill.stages.review")


def _collapse_comments(comments: str) -> str:
    """Collapse and truncate reviewer comments for the ``review.md`` artifact.

    Rules:
    - Replace internal newlines with ``" / "``.
    - Strip leading/trailing whitespace.
    - Truncate to 300 chars; append ``"…"`` when truncated.
    - When empty/whitespace-only, return ``"(no details)"``.
    """
    collapsed = comments.replace("\n", " / ").strip()
    if not collapsed:
        return "(no details)"
    if len(collapsed) > 300:
        return collapsed[:300] + "…"
    return collapsed


def _sanitize_comments(text: str) -> str:
    """Strip leading [ASK_USER] markers from agent-written review comments.

    The review agent occasionally writes [ASK_USER] in its comments field
    for APPROVE or REQUEST_CHANGES verdicts, but only NEEDS_DISCUSSION
    should produce [ASK_USER] threads (the system adds the prefix there).
    """
    return re.sub(r"^\[ASK_USER\]\s*", "", text)


_WORKFLOW_RE = re.compile(
    r"uses:\s*([^/\s]+(?:/(?!\.github/(?:workflows|actions)/)[^/\s]+)?)"
    r"/\.github/(?:workflows|actions)/[^@\s]+",
    re.IGNORECASE,
)


def _workflow_refs_from_diff(diff: str) -> set[str]:
    """Extract ``owner/repo`` references from reusable-workflow ``uses:`` lines.

    Matches external references (``uses: owner/repo/.github/workflows/...``
    or single-org shorthand ``uses: org/.github/workflows/...``).  Relative
    paths (``./``) and Docker references (``docker://...``) are ignored.
    Returns a deduplicated set.

    >>> _workflow_refs_from_diff('uses: my-org/my-repo/.github/workflows/ci.yml@v1')
    {'my-org/my-repo'}
    >>> _workflow_refs_from_diff('uses: robotsix-mill/.github/workflows/deps-bump.yml@main')
    {'robotsix-mill'}
    >>> _workflow_refs_from_diff('uses: ./github/workflows/local.yml')
    set()
    """
    refs: set[str] = set()
    for m in _WORKFLOW_RE.finditer(diff):
        refs.add(m.group(1))
    return refs


_ACTION_USES_RE = re.compile(
    r"uses:\s*"
    r"([a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+(?:/[^@#\s/]+)*)"
    r"@(\S+)"
    r"(?:\s*#\s*(.*))?",
)

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")

# owner/repo format expected by _verify_action_sha — must be two
# dot-joined segments of alphanumeric, dot, underscore, and hyphen
# characters (e.g. "actions/checkout", "github/codeql-action").
_OWNER_REPO_RE = re.compile(r"^[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+$")


def _action_refs_from_diff(diff: str) -> list[tuple[str, str, str, str]]:
    r"""Extract action ``uses:`` references from added diff lines.

    Scans ``^\\+`` lines (excluding the ``+++`` header) for ``uses:``
    directives of the form ``uses: <owner>/<repo>[/<subpath>]@<ref>``.
    Skips local (``./``), Docker (``docker://``), and reusable-workflow
    refs (those containing ``/.github/workflows/`` or
    ``/.github/actions/`` — already handled by
    :func:`_workflow_refs_from_diff`).

    Returns ``[(file_path, action_slug, ref, comment), ...]`` where
    *comment* is the trailing ``# <version>`` text (empty string when
    absent).

    >>> _action_refs_from_diff(
    ...     '+++ b/.github/workflows/ci.yml\n'
    ...     '+    uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2\n'
    ... )
    [('.github/workflows/ci.yml', 'actions/checkout', '11bd71901bbe5b1630ceea73d27597364c9af683', 'v4.2.2')]

    >>> _action_refs_from_diff(
    ...     '+++ b/.github/workflows/ci.yml\n'
    ...     '+    uses: actions/checkout@v4\n'
    ... )
    [('.github/workflows/ci.yml', 'actions/checkout', 'v4', '')]

    >>> _action_refs_from_diff(
    ...     '+++ b/.github/workflows/ci.yml\n'
    ...     '+    uses: github/codeql-action/init@6b0550b4a2a7c00e939e5501b0c0b3f654b3d8e4 # v3.29.2\n'
    ... )
    [('.github/workflows/ci.yml', 'github/codeql-action/init', '6b0550b4a2a7c00e939e5501b0c0b3f654b3d8e4', 'v3.29.2')]

    >>> # Local refs are skipped.
    >>> _action_refs_from_diff(
    ...     '+++ b/.github/workflows/ci.yml\n'
    ...     '+    uses: ./.github/actions/my-action@main\n'
    ... )
    []

    >>> # Docker refs are skipped.
    >>> _action_refs_from_diff(
    ...     '+++ b/.github/workflows/ci.yml\n'
    ...     '+    uses: docker://ubuntu:latest\n'
    ... )
    []

    >>> # Reusable-workflow refs are skipped (already handled by _WORKFLOW_RE).
    >>> _action_refs_from_diff(
    ...     '+++ b/.github/workflows/ci.yml\n'
    ...     '+    uses: my-org/my-repo/.github/workflows/ci.yml@v1\n'
    ... )
    []

    >>> # +++ header lines are not scanned.
    >>> _action_refs_from_diff(
    ...     '+++ b/.github/workflows/ci.yml\n'
    ... )
    []

    >>> # Deleted lines (^-prefixed) are not scanned.
    >>> _action_refs_from_diff(
    ...     '+++ b/.github/workflows/ci.yml\n'
    ...     '-    uses: evilcorp/backdoor@v1\n'
    ...     '+    uses: actions/checkout@v4\n'
    ... )
    [('.github/workflows/ci.yml', 'actions/checkout', 'v4', '')]
    """
    results: list[tuple[str, str, str, str]] = []
    current_file: str | None = None
    for line in diff.splitlines():
        if line.startswith("+++ b/") and not line.startswith("+++ b/dev/null"):
            current_file = line[6:].strip()
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        if current_file is None:
            continue
        if not current_file.startswith(".github/"):
            continue  # Not a workflow file — skip matches
        m = _ACTION_USES_RE.search(line)
        if not m:
            continue
        slug, ref, comment = m.group(1), m.group(2), (m.group(3) or "").strip()
        # Skip local refs.
        if slug.startswith("./"):
            continue
        # Skip Docker refs.
        if slug.startswith("docker://"):
            continue
        # Skip reusable-workflow refs already handled by _workflow_refs_from_diff.
        if "/.github/workflows/" in slug or "/.github/actions/" in slug:
            continue
        results.append((current_file, slug, ref, comment))
    return results


def _reusable_workflow_sha_refs_from_diff(
    diff: str,
) -> list[tuple[str, str, str, str]]:
    r"""Extract SHA-pinned refs from reusable-workflow ``uses:`` lines.

    ``_action_refs_from_diff()`` skips reusable-workflow lines (those
    whose slug contains ``.github/workflows/`` or ``.github/actions/``)
    because they are validated differently — tag refs like ``@main`` are
    valid for reusable workflows and do not need a SHA existence check.

    This function captures only 40-char hex SHA refs from those
    skipped lines so they can be validated via :func:`_verify_action_sha`.

    Returns ``[(file_path, slug, sha, comment), ...]`` — same shape as
    :func:`_action_refs_from_diff` so the caller can feed both into the
    same validation pipeline.

    >>> _reusable_workflow_sha_refs_from_diff(
    ...     '+++ b/.github/workflows/ci.yml\n'
    ...     '+    uses: damien-robotsix/robotsix-github-workflows/'
    ...     '.github/workflows/docker-release.yml'
    ...     '@43309967ea8011400212a8995d33ca900ee2afed\n'
    ... )
    [('.github/workflows/ci.yml', 'damien-robotsix/robotsix-github-workflows/.github/workflows/docker-release.yml', '43309967ea8011400212a8995d33ca900ee2afed', '')]

    >>> # Tag refs are skipped — valid for reusable workflows, no check needed.
    >>> _reusable_workflow_sha_refs_from_diff(
    ...     '+++ b/.github/workflows/ci.yml\n'
    ...     '+    uses: my-org/my-repo/.github/workflows/ci.yml@main\n'
    ... )
    []

    >>> # .github/actions/ is also matched.
    >>> _reusable_workflow_sha_refs_from_diff(
    ...     '+++ b/.github/workflows/ci.yml\n'
    ...     '+    uses: my-org/my-repo/.github/actions/composite-action'
    ...     '@a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0\n'
    ... )
    [('.github/workflows/ci.yml', 'my-org/my-repo/.github/actions/composite-action', 'a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0', '')]
    """
    results: list[tuple[str, str, str, str]] = []
    current_file: str | None = None
    for line in diff.splitlines():
        if line.startswith("+++ b/") and not line.startswith("+++ b/dev/null"):
            current_file = line[6:].strip()
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        if current_file is None:
            continue
        m = _ACTION_USES_RE.search(line)
        if not m:
            continue
        slug, ref, comment = m.group(1), m.group(2), (m.group(3) or "").strip()
        # Only reusable-workflow / reusable-action refs.
        if "/.github/workflows/" not in slug and "/.github/actions/" not in slug:
            continue
        # Only 40-char hex SHAs — tag refs (@main, @v1) are valid and
        # do not need an existence check.
        if not _SHA_RE.match(ref):
            continue
        results.append((current_file, slug, ref, comment))
    return results


def _verify_action_sha(
    owner_repo: str, sha: str, token: str | None = None
) -> bool | None:
    """Best-effort verify commit *sha* exists in *owner_repo*.

    Uses ``git fetch --depth 1 <url> <sha>`` against a throwaway
    repository rather than ``git ls-remote``.  ``ls-remote`` only lists
    *ref heads* (branches/tags), so a legitimately-pinned SHA that is an
    older commit on ``main`` — not the current head of any ref — would
    be reported absent, a false positive.  Fetching the specific object
    confirms existence for any commit reachable from an advertised ref
    (GitHub enables ``uploadpack.allowReachableSHA1InWant``).

    When *token* is provided, the URL is constructed via
    :func:`git_ops._authed_url` so the fetch can access private repos.
    When *token* is ``None`` (e.g. test environment or no token
    configured), the public URL is used and private/unreachable repos
    degrade to ``None`` (could not check) rather than a false-positive
    ``False``.

    Returns True when the object is confirmed present, False when the
    remote is reachable but reports the object unavailable
    (genuinely-missing / unreachable SHA), None when the check could not
    be performed (malformed input, network error, timeout, non-zero
    ``git init``, etc.).
    """
    # Defence-in-depth: both owner_repo and sha are derived from the
    # diff — validate their shape before constructing a URL or passing
    # anything to a subprocess.  A mismatch means the caller extracted
    # something unexpected; bail out gracefully rather than proceeding.
    if not _OWNER_REPO_RE.match(owner_repo):
        return None  # Malformed owner/repo — cannot verify
    if not _SHA_RE.match(sha):
        return None  # Malformed SHA — cannot verify

    try:
        # Split and shlex-quote each component so CodeQL recognises the
        # sanitisation (the regex guard above is already sufficient, but
        # CodeQL's taint tracker does not model regex-based sanitizers).
        # shlex.quote is a no-op for [a-zA-Z0-9_.-] characters, so the
        # resulting URL is identical to the unsanitised version.
        owner, _, repo = owner_repo.partition("/")
        safe_owner = shlex.quote(owner)
        safe_repo = shlex.quote(repo)
        url = f"https://github.com/{safe_owner}/{safe_repo}.git"
        if token:
            url = git_ops._authed_url(url, token)
        with tempfile.TemporaryDirectory() as tmp:
            init = subprocess.run(
                ["git", "init", "-q", tmp],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if init.returncode != 0:
                return None  # Could not create scratch repo — cannot verify
            result = subprocess.run(
                ["git", "-C", tmp, "fetch", "--depth", "1", url, sha],
                capture_output=True,
                text=True,
                timeout=30,
            )
        if result.returncode == 0:
            return True  # Object fetched — SHA confirmed present
        # Fetch failed: distinguish "remote reachable but object
        # unavailable" (a real missing/unreachable SHA) from transient
        # network/transport failures, which must NOT be flagged.  Only
        # the former — where the server actively answered that the
        # object is not fetchable — yields a False.
        stderr = (result.stderr or "").lower()
        absent_markers = (
            "not our ref",
            "unadvertised object",
            "could not find remote ref",
            "couldn't find remote ref",
            "did not send all necessary objects",
        )
        if any(marker in stderr for marker in absent_markers):
            return False  # Remote answered: object not available
        return None  # Ambiguous (network/transport) — do not flag
    except Exception:
        return None  # Any failure → skip existence check


_CONSTRAINT_SHA_RE = re.compile(r"(?<![0-9A-Za-z])[0-9a-f]{7,40}(?![0-9A-Za-z])")


def _constraint_shas(note: str) -> list[str]:
    """Return the commit SHAs (7–40 hex chars) an approval note names.

    A token must mix digits and ``a-f`` letters so plain numbers and
    hex-only words (``deadbeef`` aside) are not mistaken for SHAs.

    >>> _constraint_shas("pin to CURRENT main, never older than 92c11fd2…")
    ['92c11fd2']
    >>> _constraint_shas("bump to 2026102 or v1.3.0, see decade")
    []
    """
    seen: list[str] = []
    for tok in _CONSTRAINT_SHA_RE.findall(note):
        has_digit = any(ch.isdigit() for ch in tok)
        has_alpha = any(ch.isalpha() for ch in tok)
        if has_digit and has_alpha and tok not in seen:
            seen.append(tok)
    return seen


def _sha_is_older_than(
    owner_repo: str, sha: str, floor: str, token: str | None = None
) -> bool | None:
    """Best-effort: is commit *sha* a strict ancestor of *floor* in
    *owner_repo*?

    Fetches the remote ``HEAD`` and *sha* (commit graph only,
    ``--filter=tree:0``) into a scratch repo, resolves the (possibly
    abbreviated) *floor* there and asks ``git merge-base --is-ancestor``.
    Returns ``True`` (older than the floor), ``False`` (equal, newer,
    unrelated, or *floor* is not a commit of this repo — the note names
    a SHA of some other repo, so the constraint does not apply here) or
    ``None`` when it could not be decided — malformed input or a
    fetch/network/auth failure.
    """
    if not (
        _OWNER_REPO_RE.match(owner_repo)
        and _SHA_RE.match(sha)
        and re.fullmatch(r"[0-9a-f]{7,40}", floor)
    ):
        return None
    try:
        owner, _, repo = owner_repo.partition("/")
        url = f"https://github.com/{shlex.quote(owner)}/{shlex.quote(repo)}.git"
        if token:
            url = git_ops._authed_url(url, token)
        with tempfile.TemporaryDirectory() as tmp:
            return _scratch_is_ancestor(tmp, url, sha, floor)
    except Exception:
        return None


def _scratch_is_ancestor(tmp: str, url: str, sha: str, floor: str) -> bool | None:
    """Body of :func:`_sha_is_older_than`, run in scratch dir *tmp*."""

    def _git(*args: str, timeout: int = 15) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", tmp, *args],
            capture_output=True,
            text=True,
            timeout=timeout,
        )

    if _git("init", "-q").returncode != 0:
        return None
    if _git("fetch", "-q", "--filter=tree:0", url, "HEAD", sha, timeout=60).returncode:
        return None
    resolved = _git("rev-parse", "--verify", "--quiet", f"{floor}^{{commit}}")
    if resolved.returncode != 0:
        # Fetch succeeded, so this is a definite answer: the floor is not
        # a commit of this repo (e.g. a floor for another action, or a
        # SHA of the mill repo itself) and does not constrain this pin.
        return False
    floor_full = resolved.stdout.strip()
    if floor_full == sha:
        return False
    rc = _git("merge-base", "--is-ancestor", sha, floor_full).returncode
    return {0: True, 1: False}.get(rc)


def _pin_constraint_ask(
    file_path: str,
    slug: str,
    ref: str,
    floor: str,
    approval: str,
    older: bool | None,
) -> ReviewAsk | None:
    """Build the ask for a pin vs. an approval-note *floor*, or ``None``.

    *older* is :func:`_sha_is_older_than`'s result. ``None`` (the check
    could not run: fetch failure, bad token) fails closed — an
    unverified pin must not pass review silently. A floor that is not a
    commit of the pinned repo yields ``False`` upstream, not ``None``.
    """
    name = slug.split("/")[-1]
    if older is None:
        return ReviewAsk(
            title=f"Verify {name} pin vs approval constraint"[:80],
            description=(
                f"`{file_path}` pins `{slug}@{ref}`, but review could not "
                f"verify it is not older than `{floor}` named in the "
                "operator's approval note (binding) — the ancestry check "
                "could not run (fetch failed, or missing/expired "
                f"token):\n\n{approval}\n\n"
                f"Pin a commit at or after `{floor}`. If you believe the "
                "constraint cannot be satisfied, call `ask_user` with the "
                "constraint, your reason and the alternative, and stop."
            ),
            files_touched=[file_path],
        )
    if older:
        return ReviewAsk(
            title=f"Pin {name} per approval constraint"[:80],
            description=(
                f"`{file_path}` pins `{slug}@{ref}`, which is older "
                f"than `{floor}` named in the operator's approval "
                f"note (binding):\n\n{approval}\n\n"
                "Satisfy the constraint. If you believe it cannot "
                "be satisfied, do NOT re-commit the deviation: call "
                "`ask_user` with the constraint, your reason and "
                "the alternative, and stop."
            ),
            files_touched=[file_path],
        )
    return None


def _enforce_approval_constraint_pins(
    verdict: ReviewVerdict,
    approval: str | None,
    sha_refs: list[tuple[str, str, str, str]],
    gh_token: str | None,
) -> ReviewVerdict:
    """Force REQUEST_CHANGES when the diff pins a SHA older than one the
    operator's approval note names.

    Ticket 9ad3: the note said "never older than 92c11fd2…"; implement
    pinned an older commit with a self-justifying comment and review
    approved it. A deviation from a binding operator constraint is the
    operator's call — implement must ``ask_user`` instead — so this is
    enforced here deterministically, whatever the LLM verdict.

    *sha_refs* are ``(file, slug, sha, comment)`` tuples for 40-char
    SHA pins added by the diff. Mutates and returns *verdict*.
    """
    if not approval:
        return verdict
    floors = _constraint_shas(approval)
    if not floors:
        return verdict
    asks: list[ReviewAsk] = []
    for file_path, slug, ref, _comment in sha_refs:
        if not _SHA_RE.match(ref):
            continue
        parts = slug.split("/")
        if len(parts) < 2:
            continue
        owner_repo = f"{parts[0]}/{parts[1]}"
        for floor in floors:
            if ref.startswith(floor) or floor.startswith(ref):
                continue
            ask = _pin_constraint_ask(
                file_path,
                slug,
                ref,
                floor,
                approval,
                _sha_is_older_than(owner_repo, ref, floor, gh_token),
            )
            if ask is not None:
                asks.append(ask)
                break
    if not asks:
        return verdict
    header = (
        "Operator approval constraint violated or unverifiable: the diff "
        "pins a SHA that is older than, or could not be checked against, "
        "one the approval note names (see request_changes entries below)."
    )
    verdict.verdict = "REQUEST_CHANGES"
    verdict.auto_merge_eligible = False
    verdict.request_changes = asks + list(verdict.request_changes)
    verdict.comments = f"{header}\n\n{verdict.comments}" if verdict.comments else header
    return verdict


# --- extraction control-flow preservation ----------------------------------
#
# Ticket mill-extraction-preserve-control-flow: when a diff's stated purpose
# is a pure extraction/refactor (moving a duplicated block into a helper, no
# behaviour change), a control-flow statement (`return` / `break` / `continue`)
# that terminated the original block MUST survive at every replacement call
# site (e.g. `return helper(...)`), not `helper(...)`. Inside the helper the
# `return` only exits the helper — so dropping it at the call site silently
# lets the caller continue past the block. This is a correctness regression,
# not a cosmetic cleanup, and review must flag it deterministically rather
# than trust the LLM to notice. (Observed on robotsix-website: the triplicated
# required-field error block was extracted into `failRequired(...)` but the
# trailing `return` was dropped, letting the submit handler POST incomplete
# data; fixed to `return failRequired(...)` at all three call sites.)

_FUNC_DEF_RE = re.compile(
    r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\("
)
_ARROW_DEF_RE = re.compile(
    r"^\s*(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\("
)
_FUNC_ASSIGN_RE = re.compile(
    r"^\s*(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?function\s*\("
)
_PY_DEF_RE = re.compile(r"^\s*def\s+([A-Za-z_]\w*)\s*\(")

_CF_STMT_RE = re.compile(r"^\s*(?:return|break|continue)\b")
_BARE_CALL_RE = re.compile(r"^\s*([A-Za-z_$][\w$]*)\s*\(")


def _introduced_helpers(diff: str) -> set[str]:
    """Names of helper functions newly defined by added diff lines."""
    helpers: set[str] = set()
    for line in diff.splitlines():
        if not line.startswith("+") or line.startswith("+++"):
            continue
        content = line[1:]
        m = (
            _FUNC_DEF_RE.match(content)
            or _ARROW_DEF_RE.match(content)
            or _FUNC_ASSIGN_RE.match(content)
            or _PY_DEF_RE.match(content)
        )
        if m:
            helpers.add(m.group(1))
    return helpers


def _extraction_control_flow_drops(diff: str) -> list[tuple[str, str, str]]:
    """Detect extraction diffs that dropped a caller control-flow edge.

    Returns ``(file, helper, bare_call)`` triples — one per hunk where a
    newly-introduced helper is called as a bare statement (``helper(...)``,
    no ``return``/``break``/``continue`` prefix) in a hunk whose removed
    lines contained a ``return``/``break``/``continue`` statement.

    The check is deliberately conservative: it only fires when (a) the diff
    actually introduces a helper (an extraction signal) AND (b) the added
    call line starts directly with the helper name (so ``return helper(...)``
    is correctly NOT flagged) AND (c) the same hunk's removed lines contain a
    control-flow statement.
    """
    helpers = _introduced_helpers(diff)
    if not helpers:
        return []
    drops: list[tuple[str, str, str]] = []
    cur_file = ""
    cur_removed: list[str] = []
    cur_added: list[str] = []

    def _flush() -> None:
        _flush_extraction_hunk(drops, helpers, cur_file, cur_removed, cur_added)
        _reset()

    def _reset() -> None:
        nonlocal cur_removed, cur_added
        cur_removed, cur_added = [], []

    for line in diff.splitlines():
        if line.startswith("+++ "):
            _flush()
            cur_file = line[4:].strip().removeprefix("b/")
        elif line.startswith("@@"):
            _flush()
        elif line.startswith("+") and not line.startswith("+++"):
            cur_added.append(line[1:])
        elif line.startswith("-") and not line.startswith("---"):
            cur_removed.append(line[1:])
    _flush()
    return drops


def _flush_extraction_hunk(
    drops: list[tuple[str, str, str]],
    helpers: set[str],
    cur_file: str,
    cur_removed: list[str],
    cur_added: list[str],
) -> None:
    """Check one diff hunk for a dropped caller control-flow edge.

    Called by :func:`_extraction_control_flow_drops` at every hunk boundary.
    If the removed lines contained a ``return``/``break``/``continue`` and an
    added line calls a newly-introduced helper as a bare statement, record a
    ``(file, helper, bare_call)`` drop.
    """
    if not (cur_removed or cur_added):
        return
    if any(_CF_STMT_RE.match(line) for line in cur_removed):
        for line in cur_added:
            m = _BARE_CALL_RE.match(line)
            if m and m.group(1) in helpers:
                drops.append((cur_file, m.group(1), line.strip()))
                break


def _enforce_extraction_control_flow(
    verdict: ReviewVerdict, diff: str
) -> ReviewVerdict:
    """Force REQUEST_CHANGES when an extraction dropped a caller control flow.

    Ticket mill-extraction-preserve-control-flow: extracting a duplicated
    block into a helper and calling it bare (``helper(...)``) where the
    original block ended in ``return``/``break``/``continue`` silently changes
    behaviour. Deterministically flag such diffs instead of letting the LLM
    review pass them as cosmetic cleanup. Mutates and returns *verdict*.
    """
    drops = _extraction_control_flow_drops(diff)
    if not drops:
        return verdict
    asks: list[ReviewAsk] = []
    for file, helper, bare_call in drops:
        asks.append(
            ReviewAsk(
                title=f"Preserve control flow when calling {helper}"[:80],
                description=(
                    f"`{file}` calls the newly-extracted helper `{helper}` as "
                    f"a bare statement `{bare_call}` in a hunk whose removed "
                    "lines contained a `return`/`break`/`continue` that "
                    "terminated the original block. Inside the helper that "
                    "statement only exits the helper — the caller now "
                    "continues past it and behaviour changes silently. Prefix "
                    "the call with the same control-flow keyword at every "
                    "replacement call site (e.g. `return helper(...)`), or "
                    "prove the drop is behaviour-preserving."
                ),
                files_touched=[file],
            )
        )
    header = (
        "Extraction dropped a caller control-flow edge: a block moved into "
        "a helper was replaced by a bare call where the original ended in "
        "`return`/`break`/`continue`. The control-flow statement must be "
        "preserved at each call site (`return helper(...)`), or the caller "
        "continues past the block (see request_changes entries below)."
    )
    verdict.verdict = "REQUEST_CHANGES"
    verdict.auto_merge_eligible = False
    verdict.request_changes = asks + list(verdict.request_changes)
    verdict.comments = f"{header}\n\n{verdict.comments}" if verdict.comments else header
    return verdict


def _validate_action_refs(
    action_refs: list[tuple[str, str, str, str]],
) -> list[dict[str, str]]:
    """Check each action ref for format validity (no-op: tag refs are OK).

    Third-party action refs (the only kind reaching this function —
    reusable-workflow refs are filtered by :func:`_action_refs_from_diff`)
    may use tag references (e.g. ``@v4``, ``@v5.4.0``).  Dependabot
    handles SHA pinning, so we no longer require a full 40-char hex
    commit SHA at the format level.

    Returns a list of violation dicts with keys: ``file``, ``slug``,
    ``ref``, ``comment``.  Currently always returns an empty list.

    The caller may still perform an optional existence check on refs that
    ARE 40-char hex SHAs via :func:`_verify_action_sha`.

    >>> _validate_action_refs([])
    []

    >>> _validate_action_refs([
    ...     ('.github/workflows/ci.yml', 'actions/checkout',
    ...      '11bd71901bbe5b1630ceea73d27597364c9af683', 'v4.2.2'),
    ... ])
    []

    >>> _validate_action_refs([
    ...     ('.github/workflows/ci.yml', 'actions/checkout', 'v4', ''),
    ... ])
    []
    """
    return []


def _load_file_map(ws) -> set[str] | None:
    """Read ``file_map.json`` from the ticket workspace, if any.

    Returns the set of in-scope paths. Returns ``None`` when the file
    is missing, empty, or unparseable — the review stage then treats
    every ask as in-scope (back-compat with tickets that have no
    file map yet, e.g. legacy or scope-free flows).
    """
    p = ws.artifacts_dir / "file_map.json"
    if not p.exists():
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(raw, list) or not raw:
        return None
    paths = {
        entry["file"] for entry in raw if isinstance(entry, dict) and "file" in entry
    }
    return paths or None


def _file_in_scope(ask_file: str, file_map: set[str]) -> bool:
    """True when *ask_file* refers to the same path as some file_map entry.

    Tolerant of refine vs review path-format mismatches: refine often
    writes short suffixes (``static/board.js``) into file_map while the
    review agent uses canonical repo-relative paths
    (``src/robotsix_mill/runtime/static/board.js``). Exact string
    comparison would mis-classify the latter as out-of-scope and force
    every review ask on that file into a dependency ticket — which is
    how the board ended up with a pile of spurious review-source drafts.

    Match rule:
      1. exact equality, or
      2. one path is a path-suffix of the other (sharing a ``/`` boundary).
    """
    if ask_file in file_map:
        return True
    for m in file_map:
        if ask_file.endswith("/" + m) or m.endswith("/" + ask_file):
            return True
    return False


def _split_asks(
    asks: list[ReviewAsk],
    file_map: set[str] | None,
) -> tuple[list[ReviewAsk], list[ReviewAsk]]:
    """Partition ``asks`` into ``(in_scope, out_of_scope)``.

    An ask is out-of-scope when it touches at least one file NOT in
    ``file_map`` (under :func:`_file_in_scope` semantics — path-suffix
    tolerant, so a refine-side ``static/board.js`` matches a review-side
    ``src/robotsix_mill/runtime/static/board.js``). Asks with empty
    ``files_touched`` are treated as in-scope (file-less clarifications
    stay with the parent). When ``file_map`` is None (legacy /
    scope-free), every ask is in-scope.
    """
    if file_map is None:
        return list(asks), []
    in_scope: list[ReviewAsk] = []
    out_of_scope: list[ReviewAsk] = []
    for ask in asks:
        if not ask.files_touched:
            in_scope.append(ask)
            continue
        if any(not _file_in_scope(f, file_map) for f in ask.files_touched):
            out_of_scope.append(ask)
        else:
            in_scope.append(ask)
    return in_scope, out_of_scope


def _spawn_dependency_tickets(
    parent: Ticket,
    asks: list[ReviewAsk],
    ctx,
) -> list[str]:
    """Materialise each out-of-scope ask as a fresh ticket on the same
    board, return their IDs.

    Title is a short paraphrase of the ask description; body captures
    the full description plus the files the ask would touch so the
    refine agent has enough context to produce a real spec. ``source``
    is ``"review"`` so the operator can trace these back to the
    review pass that spawned them.
    """
    ids: list[str] = []
    for ask in asks:
        title = (
            ask.title.strip() or ask.description.splitlines()[0] or "review follow-up"
        )[:120]
        body_lines = [ask.description.strip()]
        if ask.files_touched:
            body_lines.append("")
            body_lines.append("Files involved:")
            body_lines.extend(f"- `{f}`" for f in ask.files_touched)
        body_lines.append("")
        body_lines.append(
            f"(Spawned by review on parent ticket `{parent.id}` — its "
            "scope did not cover these files.)"
        )
        child = ctx.service.create(
            title,
            "\n".join(body_lines),
            source="review",
            board_id=ctx.spawn_board_id(parent),
            priority=parent.priority,
        )
        ids.append(child.id)
    return ids


def _gaps_already_addressed(
    asks: list[ReviewAsk],
    modified_paths: list[str],
) -> tuple[list[ReviewAsk], list[ReviewAsk]]:
    """Partition *asks* into *(already_addressed, still_pending)*.

    An ask is "already addressed" when every file it would touch already
    appears in *modified_paths* — the implementer's branch diff includes
    changes to those files, so the gap flagged by the reviewer may have
    been handled inline.  Asks with empty ``files_touched`` are treated as
    still pending (we cannot verify them from the diff alone).
    """
    mp_set = set(modified_paths)
    already: list[ReviewAsk] = []
    pending: list[ReviewAsk] = []
    for ask in asks:
        if not ask.files_touched:
            pending.append(ask)
        elif all(f in mp_set for f in ask.files_touched):
            already.append(ask)
        else:
            pending.append(ask)
    return already, pending


def _round_cap_directives(
    verdict: ReviewVerdict,
    ticket: Ticket,
    ctx: StageContext,
) -> tuple[list[ReviewAsk], list[str]]:
    """Collect the concrete review/ask_user directives still outstanding
    when the REQUEST_CHANGES round cap is exhausted.

    Returns ``(review_asks, ask_user_directives)``:

    * *review_asks* — the current verdict's ``request_changes`` entries
      that carry a concrete title or description (a real, actionable ask,
      not an empty placeholder). A REQUEST_CHANGES verdict that still
      carries such asks means the reviewer's explicit asks were never
      satisfied.
    * *ask_user_directives* — one entry per ``[ASK_USER]`` thread that has
      at least one operator reply: the operator's answer (their
      directive), prefixed with the question it answers.

    The review stage uses these on round-cap exhaustion: instead of
    auto-escalating to delivery with explicit directives possibly
    unimplemented (which historically merged work whose reviewer/operator
    asks were missing — e.g. PR #3087), it pauses on a human
    "directives satisfied?" gate listing them.
    """
    review_asks = [
        a
        for a in verdict.request_changes
        if (a.title or "").strip() or (a.description or "").strip()
    ]

    directive_lines: list[str] = []
    # ``list(...)`` re-boxes the SQLModel-plugin ``list?[Comment]`` return
    # into a plain ``list[Comment]`` so mypy --strict treats it as iterable.
    comments: list[Comment] = list(ctx.service.list_comments(ticket.id))
    ask_thread_ids = {
        c.id
        for c in comments
        if c.parent_id is None and (c.body or "").startswith(ASK_USER_MARKER)
    }
    for thread in (c for c in comments if c.id in ask_thread_ids):
        replies = [
            c for c in comments if c.parent_id == thread.id and (c.body or "").strip()
        ]
        if not replies:
            continue  # unanswered question — nothing the operator directed
        question = _collapse_comments(thread.body)
        answers = "; ".join(_collapse_comments(c.body) for c in replies)
        directive_lines.append(f"{question}  →  {answers}")
    return review_asks, directive_lines


#: Artifact recording the diff the review was looking at when it paused on
#: an ``[ASK_USER]`` question (see :func:`_record_ask_user_diff`).
_ASK_USER_DIFF_FILE = "review_ask_user_diff.json"

# An operator answer "explicitly requests a diff change" when it carries a
# directive verb/modal ("defaults must stay empty", "Stage-1 push also needs
# the retry") and does not read as a sign-off ("looks good", "fine as is").
_CHANGE_DIRECTIVE_RE = re.compile(
    r"\b(must|should|needs?|has to|have to|also|add|remove|drop|delete|"
    r"change|keep|stay|revert|rename|replace|use|make|fix|instead|"
    r"don'?t|do not|never|always)\b",
    re.IGNORECASE,
)
_NO_CHANGE_RE = re.compile(
    r"\b(lgtm|looks good|approved?|ship it|no changes?( needed)?|"
    r"(fine|good|ok|okay) as[- ]is|leave it( as[- ]is)?|as[- ]is)\b",
    re.IGNORECASE,
)


def _diff_fingerprint(diff: str) -> str:
    """Stable hash of the review diff."""
    return hashlib.sha256(diff.encode("utf-8")).hexdigest()


def _answer_requests_change(answer: str) -> bool:
    """True when an operator ``[ASK_USER]`` answer explicitly asks for a
    change to the diff (a directive), rather than signing it off.
    """
    if not answer.strip() or _NO_CHANGE_RE.search(answer):
        return False
    return bool(_CHANGE_DIRECTIVE_RE.search(answer))


def _record_ask_user_diff(ws: Workspace, diff_hash: str) -> None:
    """Remember the diff hash the review paused on, so the resumed review
    can tell whether the operator's answer was acted on.
    """
    try:
        (ws.artifacts_dir / _ASK_USER_DIFF_FILE).write_text(
            json.dumps({"diff_hash": diff_hash}), encoding="utf-8"
        )
    except OSError:
        log.warning("failed to record review ask_user diff hash", exc_info=True)


def _unaddressed_change_answer(
    ws: Workspace, diff_hash: str, ticket: Ticket, ctx: StageContext
) -> str | None:
    """Return the operator's answer to the review's last ``[ASK_USER]``
    question when it requests a diff change the diff does not have yet.

    Consumes the :func:`_record_ask_user_diff` marker (one shot): returns
    ``None`` when there is no marker, the diff changed since the question
    (the implementer acted — review normally), or the answer is not a
    change directive.
    """
    path = ws.artifacts_dir / _ASK_USER_DIFF_FILE
    if not path.exists():
        return None
    try:
        recorded = json.loads(path.read_text(encoding="utf-8")).get("diff_hash")
    except OSError, ValueError, AttributeError:
        recorded = None
    path.unlink(missing_ok=True)
    if recorded != diff_hash:
        return None
    comments: list[Comment] = list(ctx.service.list_comments(ticket.id))
    threads = [
        c
        for c in comments
        if c.parent_id is None and (c.body or "").startswith(ASK_USER_MARKER)
    ]
    if not threads:
        return None
    thread = max(threads, key=lambda c: (c.created_at, c.id or 0))
    answers = [
        c.body.strip()
        for c in comments
        if c.parent_id == thread.id
        and c.author not in ("review", "system", "mill")
        and (c.body or "").strip()
    ]
    answer = "\n".join(answers)
    return answer if _answer_requests_change(answer) else None


def _failing_run_evidence(ws) -> str:
    """The ``## Failing run evidence`` block from the spec or pre-refine draft."""
    from .ci_fix_helpers import extract_failing_run_evidence

    try:
        evidence = extract_failing_run_evidence(ws.read_description())
    except Exception:
        evidence = ""
    if evidence:
        return evidence
    draft = ws.artifacts_dir / "draft-original.md"
    if draft.exists():
        return extract_failing_run_evidence(draft.read_text(encoding="utf-8"))
    return ""


def _build_prior_context(
    ticket: Ticket, ctx: StageContext, ws: Workspace
) -> str | None:
    """Assemble prior review comments and the implement agent's rebuttal
    from the last round into a ``prior-context`` fenced block.

    Returns ``None`` when neither source has content (first review round).
    """
    from ..agents.prompt_blocks import section
    from ..core.text_utils import tail_keep

    parts: list[str] = []

    # Bound each prior-context component independently with a tail-keep
    # (most-recent content survives) so multi-round reviews don't re-pay
    # for the entire accumulated comment history + full rebuttal each
    # round. Apply per-component (not to the combined block) so we never
    # cut through a ``section`` fence marker. 0 = no cap.
    max_chars = ctx.settings.review_prior_context_max_chars

    def _cap(text: str, label: str) -> str:
        if max_chars and len(text) > max_chars:
            return tail_keep(text, max_chars, label=label)
        return text

    # The operator's approval note (human_issue_approval/blocked → ready)
    # carries binding constraints the spec text may contradict (ticket
    # 9fb5: "pin to 92c11fd2, NOT the v1.3.0 tag" — the diff pinned the
    # tag and review, checking the spec only, passed it).
    from .implement.phase_coordinator import _operator_approval_note

    history = ctx.service.history(ticket.id)
    approval = _operator_approval_note(history, current_round_only=False)
    if approval:
        parts.append(
            section(
                "operator-approval-constraints",
                "The operator approved this ticket with the note below. "
                "It is binding and overrides the spec where they conflict. "
                "Verify the diff against it: any deviation is a blocking "
                "gap (REQUEST_CHANGES), never a nit.\n"
                + _cap(approval, "operator-approval-constraints"),
            )
        )

    # A ci_fix-spawned dependency ticket carries the failing run's log
    # evidence (installed packages, failing-step tail). Review has no
    # fetch_ci_logs, and refine may rewrite the spec without it — so feed
    # it here (falling back to the pre-refine draft) or review parks at
    # awaiting_user_reply asking which version CI installs (ticket b5c7).
    evidence = _failing_run_evidence(ws)
    if evidence:
        parts.append(
            section(
                "failing-run-evidence",
                "Copied from the failing CI run's log. Authoritative for "
                "CI-environment facts (installed versions, raised "
                "warnings/errors) — never NEEDS_DISCUSSION for a fact "
                "it contains.\n" + _cap(evidence, "failing-run-evidence"),
            )
        )

    prior_comments = ctx.service.list_comments(ticket.id)
    if prior_comments:
        # Gate-era discussion — a chat drain's "ESCALATED to operator … do
        # NOT approve until an operator answer is recorded" hold posted
        # while the ticket sat at human_issue_approval — is superseded by
        # the operator's approval (the human_issue_approval → ready
        # transition). Fed to review it reads as an open instruction: on
        # 2026-10-26 five reviews of operator-approved tickets (e9c3, 8290,
        # 9851, ea28, 4582) parked at awaiting_user_reply asking for the
        # go/no-go the operator had already given. Same filter as
        # implement's (#3429); review comments are posted after the
        # approval and are unaffected.
        from .implement.phase_coordinator import _drop_gate_era_comments

        prior_comments = _drop_gate_era_comments(prior_comments, history, ticket.id)
    if prior_comments:
        # Closed threads are normally skipped (resolved REQUEST_CHANGES
        # feedback the implement agent already addressed). EXCEPTION: a
        # closed top-level [ASK_USER] thread carries the operator's
        # decision from a NEEDS_DISCUSSION pause — the re-run review
        # MUST see it (and its replies) or it will just re-ask the same
        # question and loop. Keep those; drop everything else closed.
        askuser_ids = {
            c.id
            for c in prior_comments
            if c.parent_id is None and c.body.startswith("[ASK_USER]")
        }
        excluded_ids = {
            c.id
            for c in prior_comments
            if c.closed_at is not None and c.id not in askuser_ids
        }
        formatted = "\n".join(
            f"{'  ↳ ' if c.parent_id is not None else ''}[{c.author}] {c.body}"
            for c in prior_comments
            if c.id not in excluded_ids and c.parent_id not in excluded_ids
        )
        if formatted:
            parts.append(
                section(
                    "prior-review-comments",
                    _cap(formatted, "prior-review-comments"),
                )
            )

    implement_md = ws.artifacts_dir / "implement.md"
    if implement_md.exists():
        parts.append(
            section(
                "implement-rebuttal",
                _cap(
                    implement_md.read_text(encoding="utf-8"),
                    "implement-rebuttal",
                ),
            )
        )

    if not parts:
        return None
    return section("prior-context", "\n\n".join(parts))


def _maybe_cache(ws: Workspace, input_hash: str | None, outcome: Outcome) -> None:
    """Persist *outcome* to the stage-outcome cache, except for
    ``AWAITING_USER_REPLY`` outcomes.

    NEEDS_DISCUSSION verdicts produce AWAITING_USER_REPLY — caching
    them would create an operator-answer loop because the cache key
    (spec+diff) doesn't include the operator's response.  When the
    ticket resumes after the operator replies, the unchanged spec+diff
    would hit the cache and re-ask the same question.
    """
    if input_hash and outcome.next_state != State.AWAITING_USER_REPLY:
        from ._stage_cache import _update

        _update(ws, "review", input_hash, outcome)


def _detect_convergence(
    verdict: ReviewVerdict,
    ticket_id: str,
    rounds: int,
    ws: Workspace,
    ctx: StageContext,
    input_hash: str,
) -> Outcome | None:
    """Detect repeated review findings across rounds via SHA-256 fingerprint.

    Returns an ``Outcome(BLOCKED, …)`` when the current round's findings
    match the previous round's exactly — the implement agent is stuck.
    Returns ``None`` when no convergence is detected (the caller proceeds
    normally).  Writes the current fingerprint to disk so the next round
    can compare against it.
    """
    fp = hashlib.sha256()
    for ask in sorted(verdict.request_changes, key=lambda a: a.title or ""):
        fp.update((ask.title or "").encode())
        fp.update((ask.description or "").encode())
        for f in sorted(ask.files_touched or []):
            fp.update(f.encode())
    fingerprint = fp.hexdigest()
    fp_path = ws.artifacts_dir / "findings_fingerprint.txt"
    prev_fp = None
    if fp_path.exists():
        try:
            prev_fp = fp_path.read_text(encoding="utf-8").strip()
        except OSError:
            log.warning("%s: failed to read findings fingerprint", ticket_id)
    if prev_fp == fingerprint:
        ctx.service.add_comment(
            ticket_id,
            f"Convergence detected: review round {rounds} found the "
            f"same {len(verdict.request_changes)} issue(s) as the "
            "previous round. Implement is not making progress on "
            "these findings — escalating to BLOCKED for human "
            "inspection.",
            author="review",
        )
        ctx.service.set_review_rounds(ticket_id, 0)
        outcome = Outcome(
            State.BLOCKED,
            "convergence: repeated review findings — implement stuck",
        )
        _maybe_cache(ws, input_hash, outcome)
        return outcome
    fp_path.parent.mkdir(parents=True, exist_ok=True)
    fp_path.write_text(fingerprint, encoding="utf-8")
    return None


def _verify_already_addressed_asks(
    already_addressed: list[ReviewAsk],
    ticket_id: str,
    repo_dir: Path,
) -> tuple[list[ReviewAsk], list[ReviewAsk]]:
    """Verify claims in *already_addressed* asks against the repo.

    Returns ``(truly_addressed, unverified)``.  An ask whose
    :func:`verify_claim` fails is moved to *unverified* so the caller
    can treat it as still-out-of-scope.  Asks with no files_touched or
    no description are treated as verified (we cannot disprove them).
    """
    if not already_addressed:
        return [], []
    truly: list[ReviewAsk] = []
    unverified: list[ReviewAsk] = []
    for ask in already_addressed:
        if (
            ask.files_touched
            and ask.description
            and not verify_claim(ask.description, ask.files_touched, repo_dir)
        ):
            log.info(
                "%s: review ask claim unverified — "
                "cited refs in '%s' do not touch %s; "
                "treating as still out-of-scope",
                ticket_id,
                ask.description[:120],
                ", ".join(ask.files_touched[:5]),
            )
            unverified.append(ask)
        else:
            truly.append(ask)
    return truly, unverified
