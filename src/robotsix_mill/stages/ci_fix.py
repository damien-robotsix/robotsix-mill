"""CI-fix stage: FIXING_CI -> IMPLEMENT_COMPLETE (fix succeeded) | BLOCKED.

When the merge stage detects a mergeable PR with failing remote CI
checks, it transitions the ticket to FIXING_CI.  This stage invokes
the ci-fix agent to auto-resolve the failures, commits locally, and
force-pushes only the ticket branch.  On success the ticket goes back
to IMPLEMENT_COMPLETE so the merge stage re-verifies both gates before
promoting to HUMAN_MR_APPROVAL.

Failure after max attempts escalates to BLOCKED (resumable).
"""

from __future__ import annotations

import concurrent.futures
import contextvars
import json
import logging
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .. import sandbox
from ..agents.ci_fixing import CiFixResult, run_ci_fix_agent
from ..agents.report_issue import make_report_issue_tool
from ..agents.runners.diagnostic_events import emit_diagnostic_event
from ..agents.runners.pass_runner import load_memory, persist_memory
from ..agents.runners.repo_setting_block_runner import (
    escalate_app_checks_permission,
    escalate_repo_setting_block,
)
from ..config import target_branch_for
from ..core.models import SourceKind, Ticket
from ..core.states import State
from ..runtime import tracing
from ..scm.forge import get_forge, rate_limit
from ..scm.forge.auth import (
    _resolve_remote_url,
    github_push_token,
    github_token,
    invalidate_github_token,
    push_with_token_retry,
)
from ..scm.forge.github import _parse_owner_repo
from ..scm.vcs import git_ops
from . import ci_fix_audit, ci_fix_recurrence, dependency_fix
from ._ci_fix_checkpoint import (
    CiFixCheckpoint,
    build_ci_fix_checkpoint_resume_history,
    clear_ci_fix_checkpoint,
    load_ci_fix_checkpoint,
)
from ._coordinator_cap import effective_coordinator_max_tool_calls
from .base import Outcome, Stage, StageContext
from .ci_failure_buckets import (
    classify_ci_failure,
    is_formatter_only_failure,
    is_non_code_fixable_failure,
)
from .ci_fix_analysis import (
    _build_failure_detail,
    _check_merge_conflict,
    _write_failing_summary_artifact,
)
from .ci_fix_codeql import (
    _CODQL_FP_TRIAGE_VERDICTS,
    _codeql_block_note,
    _partition_open_alerts,
    _try_codeql_fp_triage,
)
from .ci_fix_gate import (
    failing_run_commands,
    self_introduced_gate_commands,
    self_introduced_gate_hint,
    workflow_toolchain_pins,
)
from .ci_fix_helpers import (
    _CI_ATTEMPT_CHECKSET,
    _CI_FAILURE_FINGERPRINT,
    _CI_IDENTICAL_FAILURE_COUNT,
    _CI_REFRESH_COUNTER,
    _CI_TOTAL_ATTEMPT_COUNT,
    _CODQL_CHECK_NAMES,
    _check_upstream_ci_breakage,
    _ci_failure_fingerprint,
    _detect_merge_conflict,
    _FailingContext,
    _format_alert_refs,
    _normalize_ci_failure_reason,
    _read_counter,
    _workspace_repo_dir,
    _write_counter,
    _write_text,
    advisory_dedup_label,
    build_concrete_remediation,
    build_failing_run_evidence,
    confirm_failure_on_target,
    extract_advisory_ids,
    is_environment_drift_attribution,
    target_head_green,
)
from .ci_infra_block import (
    INFRA_ACCOUNT_BLOCKED,
    checks_unreadable,
    classify_ci_run,
    classify_repo_setting_block,
    infra_account_block_note,
    repo_setting_block_note,
)
from .ci_stale_gate import _parse_ts

log = logging.getLogger("robotsix_mill.stages.ci_fix")

# Maximum characters to read from the ci_fix_history.md file when
# injecting previous attempts into the next prompt.  Keeps the LLM
# context bounded while still surfacing the most recent attempts.
_CI_FIX_HISTORY_MAX_CHARS = 4000

# Maximum number of ``## Attempt`` entries retained in ci_fix_history.md.
# The write path trims to this many so the file does not grow unboundedly
# per ticket.
_CI_FIX_HISTORY_MAX_ENTRIES = 20

# Bounded push-retry budget for re-landing an agent's DONE push when the
# post-check sees remote HEAD != local HEAD. Each attempt fetches + rebases
# the branch onto its current remote tip and re-pushes with lease — the
# agent's fix is still only local, so it is replayed on the freshest remote
# state. Only after the budget is exhausted does the stage block for a human.
_CI_PUSH_RETRY_BUDGET = 3

# Records the merged dependency-fix ticket id a stale out-of-scope failure
# was already re-checked against, so the re-check fires once per fix.
_CI_MERGED_RECHECK = "ci_fix_merged_recheck.txt"

# Stable mill-infra gap id for "the repo needs a language toolchain (e.g.
# dart/flutter) that the network-isolated ci-fix sandbox does not have".
# Used as the dedup key for the single mill-infra routing ticket filed once
# per repo+toolchain, and stamped into every short-circuit note so the gap
# is infra-visible and greppable.
_MISSING_TOOLCHAIN_GAP_ID = "ci_fix_missing_dart_toolchain"

# Per-ticket "already diagnosed OUT_OF_SCOPE" memo.  Keyed on the stable
# check-name + normalized-annotation signature, so a pre-existing gate
# failure outside the ticket's diff is re-routed straight into the OOS
# handling on the next cycle — re-consulting origin/main and either closing
# (green) or re-parking on the reused fix ticket (still red) — WITHOUT
# re-invoking the LLM agent.  Bound to the most recent distinct keys so it
# cannot grow unboundedly per ticket.
_CI_OOS_SEEN = "ci_fix_oos_seen.json"
_CI_OOS_SEEN_MAX_KEYS = 12


def _oos_seen_key(failing: list[dict[str, Any]], failing_summary: str) -> str:
    """Stable per-ticket key identifying an OUT_OF_SCOPE CI failure.

    Thin alias of :func:`_normalize_ci_failure_reason` — the "check-name +
    annotation signature" digest.  Strips ``path:line`` prefixes and
    timestamps, so a given check/annotation hashes identically across cycles
    even when run ids / line numbers drift.
    """
    return _normalize_ci_failure_reason(failing, failing_summary)


def _load_oos_seen(ctx: StageContext, ticket: Ticket) -> dict[str, dict[str, Any]]:
    """Best-effort read of the per-ticket OOS-seen memo.

    Returns ``{}`` when the file is missing or corrupt so the caller treats
    the failure as not-yet-diagnosed (the agent runs as today).
    """
    try:
        path = ctx.service.workspace(ticket).artifacts_dir / _CI_OOS_SEEN
        if not path.exists():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        log.warning(
            "%s: failed to read oos-seen memo — starting fresh",
            ticket.id,
            exc_info=True,
        )
        return {}


def _save_oos_seen(
    ctx: StageContext, ticket: Ticket, memo: dict[str, dict[str, Any]]
) -> None:
    """Best-effort bounded write of the per-ticket OOS-seen memo.

    Prunes to the most recent ``_CI_OOS_SEEN_MAX_KEYS`` distinct keys (oldest
    first) on write.  A write failure is logged, never raised.
    """
    try:
        if len(memo) > _CI_OOS_SEEN_MAX_KEYS:
            # Dict preserves insertion order, so the trailing slice holds the
            # most recently recorded keys.
            trimmed: dict[str, dict[str, Any]] = {}
            for key in list(memo.keys())[-_CI_OOS_SEEN_MAX_KEYS:]:
                trimmed[key] = memo[key]
            memo = trimmed
        path = ctx.service.workspace(ticket).artifacts_dir / _CI_OOS_SEEN
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(memo), encoding="utf-8")
    except Exception:
        log.warning(
            "%s: failed to save oos-seen memo",
            ticket.id,
            exc_info=True,
        )


def _is_budget_cap_error(exc: BaseException) -> bool:
    """Whether *exc* is an operationally-resumable agent budget cap.

    Covers pydantic-ai's ``UsageLimitExceeded`` (raised both by the
    request-limit cap and by the ci_fix tool-call checkpoint boundary) and
    the mill ``AgentBudgetError`` wrapper, plus a message fallback so a
    re-wrapped cause still matches.
    """
    from ..agents.coding import AgentBudgetError

    budget_types: tuple[type[BaseException], ...] = (AgentBudgetError,)
    try:
        from pydantic_ai.exceptions import UsageLimitExceeded

        budget_types = (AgentBudgetError, UsageLimitExceeded)
    except Exception:  # pragma: no cover - import guard
        pass

    if isinstance(exc, budget_types):
        return True
    msg = str(exc).lower()
    return "usagelimit" in msg or "resumable (move to ready)" in msg


def _trim_ci_fix_history(path: Path, max_entries: int) -> None:
    """Rewrite *path* keeping only its most recent *max_entries* attempts.

    ``ci_fix_history.md`` accumulates one ``## Attempt`` block per cycle;
    this keeps the file bounded.  Best-effort: read/parse failures are
    logged and leave the file untouched.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except Exception:
        log.warning("failed to read ci_fix_history.md for trimming (%s)", path)
        return
    # The first chunk is the header preamble; each subsequent chunk is the
    # body of one ``## Attempt`` block preceding the next marker.  Rejoining
    # the tail keeps the marker that preceded the first retained block.
    chunks = text.split("## Attempt")
    header = chunks[0]
    attempts = chunks[1:]
    if len(attempts) <= max_entries:
        return
    trimmed = header + "## Attempt" + "## Attempt".join(attempts[-max_entries:])
    try:
        path.write_text(trimmed, encoding="utf-8")
    except Exception:
        log.warning("failed to trim ci_fix_history.md %s", path)


def _load_ci_fix_history(ctx: StageContext, ticket: Ticket) -> str:
    """Load the compacted ci-fix attempt history for *ticket*.

    Returns the tail of ``ci_fix_history.md`` (up to
    ``_CI_FIX_HISTORY_MAX_CHARS``) or an empty string when no history
    exists yet.  Best-effort: read failures return an empty string.
    """
    try:
        path = ctx.service.workspace(ticket).artifacts_dir / "ci_fix_history.md"
        if not path.exists():
            return ""
        text = path.read_text(encoding="utf-8")
        if len(text) > _CI_FIX_HISTORY_MAX_CHARS:
            text = text[-_CI_FIX_HISTORY_MAX_CHARS:]
        return text
    except Exception:
        log.warning(
            "%s: failed to read ci_fix_history.md — proceeding without prior attempts",
            ticket.id,
            exc_info=True,
        )
        return ""


def _extract_check_names(failing_summary: str) -> str:
    """Extract a short, human-readable list of failing CI check names.

    The dispatch summary is built by :func:`_build_failing_summary` and
    uses ``## ❌ FAILED: <name>`` and ``## ✅ PASSED: <name>`` headers.
    For CodeQL-only failures the summary may start with a compact bold
    alert block (``**CodeQL alerts to fix**``).

    Returns a comma-separated string (truncated to 200 chars) or
    ``"(unknown)"`` when the summary is empty or no failing check can
    be identified.
    """
    if not failing_summary:
        return "(unknown)"
    names: list[str] = []
    for line in failing_summary.strip().splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        # ``## ❌ FAILED: <name>`` — the primary check-name format.
        if stripped.startswith("## ") and "❌ FAILED:" in stripped:
            # Extract the name after the indicator.
            _, _, name = stripped.partition("❌ FAILED:")
            name = name.strip()
            if name:
                names.append(name)
            continue
        # Compact CodeQL alert block header (see ``_format_alert_summary_block``).
        # This appears at the very top when CodeQL is the only failing check.
        if stripped.startswith("**CodeQL alerts") and "**" in stripped[2:]:
            names.append("CodeQL code-scanning")
    if not names:
        return "(unknown)"
    result = ", ".join(names)
    return result[:200]


# Tokens that identify the linkcheck (lychee) job by its check name.
_LINKCHECK_NAME_TOKENS = ("link", "lychee")


def _is_linkcheck_check_name(name: str) -> bool:
    """True when a failing check name is the linkcheck (lychee) job itself.

    Deliberately broad ("link"/"lychee") — the caller pairs it with
    ``is_transient_lychee_network_failure`` (which requires actual lychee
    ``[ERR]``/``[TIMEOUT]`` output), so the combination pins the failure to
    the linkcheck job without needing every repo's exact job name.
    """
    low = (name or "").lower()
    return any(token in low for token in _LINKCHECK_NAME_TOKENS)


def _emit_ci_failure_event(
    ticket: Ticket,
    ctx: StageContext,
    failing: list[dict[str, Any]],
    failing_summary: str,
) -> None:
    """Emit a ``CI_FAILURE`` diagnostic event for the current failure.

    Uses the existing :func:`_normalize_ci_failure_reason` to compute a
    stable key so recurring failure modes cluster.  Deduplicates on
    ``(ticket.id, normalized_key)`` so retries of the same failure on
    the same ticket do not flood the category.

    Resolves *board_id* from ``ctx.repo_config.board_id``, falling back
    to ``ticket.board_id`` so that a missing or unresolvable repo config
    (e.g. ``_repo_config_for_ticket`` returning ``None``) never silently
    skips the emission.
    """
    try:
        board_id = (
            ctx.repo_config.board_id
            if ctx.repo_config and ctx.repo_config.board_id
            else (ticket.board_id or "")
        )
        if not board_id:
            log.warning(
                "%s: no board_id available (repo_config=%s, ticket.board_id=%s) — "
                "emitting CI_FAILURE event with empty board_id",
                ticket.id,
                ctx.repo_config.board_id if ctx.repo_config else None,
                ticket.board_id,
            )
            # Still emit — an event with an empty board_id is better than
            # a silent drop that starves the recurring-category pipeline.
            board_id = ""
        normalized_key = _normalize_ci_failure_reason(failing, failing_summary)
        names = [chk.get("name", "?") for chk in failing]
        reason = f"failing checks: {', '.join(names)}"
        klass = classify_ci_failure(failing, failing_summary)
        emitted = emit_diagnostic_event(
            ctx.settings,
            board_id,
            category="CI_FAILURE",
            ticket_id=ticket.id,
            reason=reason,
            normalized_key=normalized_key,
            bucket=klass.bucket,
            root_cause=klass.root_cause,
            prevention_rule=klass.prevention_rule,
        )
        if emitted:
            log.info(
                "%s: emitted CI_FAILURE event (board_id=%s, key=%s, bucket=%s)",
                ticket.id,
                board_id,
                normalized_key,
                klass.bucket,
            )
        else:
            log.warning(
                "%s: CI_FAILURE event NOT emitted (duplicate or write failure, "
                "board_id=%s, key=%s)",
                ticket.id,
                board_id,
                normalized_key,
            )
    except Exception:
        log.exception("%s: failed to emit CI_FAILURE event", ticket.id)


def _merge_in_head(
    repo_dir: str, merge_sha: str, head_sha: str, target_branch: str
) -> bool | None:
    """Whether commit *merge_sha* is an ancestor of *head_sha* in *repo_dir*.

    Fetches ``origin/<target_branch>`` once when *merge_sha* is not yet in
    the clone. Returns ``None`` when either commit is unavailable or git
    fails, so the caller can fall back to a weaker heuristic.
    """
    repo = Path(repo_dir)
    if not (repo / ".git").exists():
        return None

    def _git(*args: str) -> int:
        try:
            return subprocess.run(  # noqa: S603
                ["git", "-C", str(repo), *args],  # noqa: S607
                capture_output=True,
                text=True,
                timeout=60,
            ).returncode
        except OSError, subprocess.SubprocessError:
            return -1

    def _has(sha: str) -> bool:
        return _git("cat-file", "-e", f"{sha}^{{commit}}") == 0

    if not _has(merge_sha):
        git_ops.refresh_origin_target(repo, target_branch)
    if not _has(merge_sha) or not _has(head_sha):
        return None
    rc = _git("merge-base", "--is-ancestor", merge_sha, head_sha)
    return {0: True, 1: False}.get(rc)


def _emit_ci_fix_resolved_event(
    ticket: Ticket,
    ctx: StageContext,
    failing: list[dict[str, Any]],
    failing_summary: str,
    result: CiFixResult,
) -> None:
    """Emit a ``CI_FIX_RESOLVED`` event when the ci-fix agent turned CI green.

    Same bucket / key as the matching ``CI_FAILURE`` event so the
    ``ci_prevention_rules`` pass can pair them; the agent's own summary of
    what it changed becomes the ``root_cause`` (it is far more specific
    than the deterministic log pick) and its ``pattern_approach``, when
    given, replaces the default prevention rule.
    """
    try:
        board_id = (
            ctx.repo_config.board_id
            if ctx.repo_config and ctx.repo_config.board_id
            else (ticket.board_id or "")
        )
        klass = classify_ci_failure(failing, failing_summary)
        names = [chk.get("name", "?") for chk in failing]
        emit_diagnostic_event(
            ctx.settings,
            board_id,
            category="CI_FIX_RESOLVED",
            ticket_id=ticket.id,
            reason=f"fixed checks: {', '.join(names)}",
            normalized_key=_normalize_ci_failure_reason(failing, failing_summary),
            bucket=klass.bucket,
            root_cause=(result.summary or klass.root_cause)[:500],
            prevention_rule=(result.pattern_approach or klass.prevention_rule)[:500],
        )
    except Exception:
        log.exception("%s: failed to emit CI_FIX_RESOLVED event", ticket.id)


def _enrich_reused_fix_spec(
    ctx: StageContext,
    fix_id: str,
    remediation: str,
    from_ticket: Ticket,
) -> None:
    """Append the concrete remediation extracted by this pass to an existing
    fix ticket that a later parent is reusing, and re-drive it when it is
    parked BLOCKED.

    Scenario (ci-fix gap ``ci-fix-out-of-scope-spec-embeds-concrete-remediation``):
    the first out-of-scope spawn carried a vague spec ("depends on which CVE
    Trivy reports") and its implement pass BLOCKED the fix ticket.  Later
    passes know more (the concrete CVE + failing run id), but spawning a
    duplicate only parked on the stuck anchor.  Updating the existing
    ticket's spec and re-enqueuing it hands the concrete target to the same
    ticket instead.

    No-op when *remediation* is empty or the fix ticket already carries a
    concrete-remediation block (so re-parking from many parents enriches at
    most once and is idempotent across cycles).
    """
    if not remediation:
        return
    fix = ctx.service.get(fix_id)
    if fix is None:
        return
    try:
        body = ctx.service.workspace(fix).read_description() or ""
        if "## Concrete remediation from the failing run" in body:
            return
        ctx.service.workspace(fix).write_description(
            body.rstrip() + "\n\n" + remediation
        )
    except Exception:
        log.warning(
            "%s: failed to enrich reused fix spec with concrete remediation",
            fix_id,
        )
        return
    try:
        ctx.service.add_history_note(
            fix_id,
            f"spec enriched with concrete remediation extracted from a later "
            f"out-of-scope pass routed from {from_ticket.id}",
        )
    except Exception:
        log.warning("%s: failed to record remediation-enrich note", fix_id)
    if fix.state is State.BLOCKED:
        try:
            ctx.service.transition(
                fix_id,
                State.READY,
                note=f"spec updated with concrete remediation (from "
                f"{from_ticket.id}); re-driven",
            )
        except Exception:
            log.warning("%s: failed to re-drive parked fix after spec update", fix_id)


def _required_toolchain_binaries(repo_dir: str | Path) -> list[str]:
    """Return the language-toolchain binaries *repo_dir* needs to reproduce CI.

    Currently a Flutter/Dart repo (a ``pubspec.yaml`` at the repo root)
    requires both ``dart`` and ``flutter`` in the ci-fix sandbox. Returns
    ``[]`` when the repo has no such requirement, so the deterministic
    toolchain-missing gate is a no-op for every other repo. Pure function —
    no sandbox or network access.
    """
    if (Path(repo_dir) / "pubspec.yaml").exists():
        return ["dart", "flutter"]
    return []


class CIFixStage(Stage):
    """Check forge CI status and run automated fix logic to resolve CI failures on the ticket branch."""

    name = "ci_fix"
    input_state = State.FIXING_CI
    traced = False

    def __init__(self) -> None:
        super().__init__()
        self._last_agent_timed_out = False
        self._last_agent_timeout_elapsed: float = 0.0
        self._last_agent_crash_detail: str | None = None
        self._last_agent_budget_capped = False

    def run(self, ticket: Ticket, ctx: StageContext) -> Outcome:
        """Process a FIXING_CI ticket: poll forge CI status on the ticket branch and, on failure, run the automated CI-fix agent to push corrective commits."""
        # Back off when the GitHub quota is nearly exhausted: wait for the
        # reset (same-state re-poll, one log line per hour) rather than
        # re-polling check_status every cycle against a 403 wall.
        skip = rate_limit.should_skip(ctx.settings)
        if skip is not None:
            rate_limit.log_skip(log, f"{ticket.id}: ci_fix", skip)
            return Outcome(ticket.state)
        # Clone phase: guards, branch resolution, and CI status routing.
        resolved = self._resolve_clone_and_status(ticket, ctx)
        if isinstance(resolved, Outcome):
            return resolved
        (
            repo_dir,
            branch,
            failing_summary,
            failing,
            alerts,
            changed_paths,
            alerts_unreadable,
            head_sha,
            _failing_run_ids,
            _failing_run_urls,
        ) = resolved

        # --- Emit CI_FAILURE diagnostic event ---
        # Every time the stage confirms CI is genuinely failing, record a
        # bucketed diagnostic event so the ci_prevention_rules pass can
        # distil recurring failure classes into implement-ledger rules.
        _emit_ci_failure_event(ticket, ctx, failing, failing_summary)

        # --- Repository-setting gate (before spending any attempt) ---
        # A check refused because a GitHub repo setting is off (Dependency
        # graph, code scanning) cannot be fixed by code, and the fleet has no
        # admin credential to flip it. Block immediately with the setting
        # named (not auto-resumable) and escalate once to the operator.
        setting_outcome = self._handle_repo_setting_block(
            ticket, ctx, failing, failing_summary
        )
        if setting_outcome is not None:
            return setting_outcome

        # --- Upstream CI breakage check ---
        # Before consuming any ci-fix attempts, check whether the target
        # branch's CI is also failing with the same checks.  If so, the
        # failure is pre-existing (not caused by this PR) — block
        # immediately rather than burning cycles on an unfixable failure.
        upstream_block = _check_upstream_ci_breakage(
            ticket.id,
            ctx.settings,
            ctx.repo_config,
            repo_dir,
            failing,
            ticket_source=ticket.source,
        )
        if upstream_block is not None:
            return Outcome(State.BLOCKED, upstream_block)

        # --- Infra account-block gate (before spending any attempt) ---
        # When GitHub refuses to START hosted jobs (failed payment /
        # spending-limit cap), the run concludes ``failure`` with empty
        # ``steps`` and a single billing check-run annotation. No code edit
        # can fix that, and every re-run is refused the same way — running
        # the ci_fix agent burns an implement-class session on an unfixable
        # condition (the 4-day, 15-ticket outage of 2026-09-18). Detect the
        # signature from the failing checks' annotations and park the ticket
        # immediately; the account-block recovery pass raises a single
        # fleet-wide escalation and auto-resumes once hosted CI works again.
        # On a private repo whose App lacks ``checks: read`` the annotation is
        # a 403; escalate that permission gap once (the classifier then keys
        # on every job being stepless).
        if checks_unreadable({"failing": failing}):
            escalate_app_checks_permission(ctx.settings, ticket.id)
        if classify_ci_run({"failing": failing}) == INFRA_ACCOUNT_BLOCKED:
            log.warning(
                "%s: CI refused by GitHub (account/billing block) — parking "
                "BLOCKED without running ci_fix",
                ticket.id,
            )
            return Outcome(State.BLOCKED, infra_account_block_note())

        # --- Early guard: CodeQL failing but alerts unreadable (403) ---
        # When CodeQL is among the failing checks and the alerts API
        # returned 403 (permission gap), block immediately with an
        # actionable note — the ci-fix agent must never reach the
        # blind-suppression path when alert details are unavailable.
        if alerts_unreadable and any(
            any(
                token in (chk.get("name") or "").lower() for token in _CODQL_CHECK_NAMES
            )
            for chk in failing
        ):
            codeql_note = _codeql_block_note(
                failing, alerts, changed_paths, alerts_unreadable=True
            )
            return Outcome(State.BLOCKED, codeql_note or "")

        # --- CodeQL FP triage: early trigger before consuming attempts ---
        # If CodeQL is the sole remaining red check, try FP triage
        # immediately.  The triage call has its own guardrails
        # (feature flag, run-once sentinel, eligible alerts, etc.) and
        # returns None when not applicable.
        triage_outcome = _try_codeql_fp_triage(
            ticket, ctx, failing, alerts, changed_paths
        )
        if triage_outcome is not None:
            return triage_outcome

        # Identical-failure gate: when the same CI failure fingerprint repeats
        # ci_fix_max_identical_failures times in a row, escalate to BLOCKED.
        identical_outcome = self._check_consecutive_identical_failure(
            ticket, ctx, failing_summary, head_sha
        )
        if identical_outcome is not None:
            return identical_outcome

        # --- Non-code-fixable scanner gate (before spending any opus attempt) ---
        # Secret-scan / gitleaks / license-scan findings require human
        # remediation (remove the secret from history and rotate it, resolve
        # the license violation) — no code edit the ci-fix agent can make will
        # turn the check green.  Skip the multi-attempt LLM fix loop entirely:
        # emit a single cheap deterministic diagnostic and BLOCK for a human,
        # rather than looping opus attempts that cannot converge (~$10/session
        # observed on a secret-scan failure).
        non_fixable_outcome = self._handle_non_code_fixable_failure(
            ticket, ctx, failing, failing_summary
        )
        if non_fixable_outcome is not None:
            return non_fixable_outcome

        # --- Missing-language-toolchain short-circuit (before the LLM agent) ---
        # When the repo needs a language toolchain the network-isolated
        # ci-fix sandbox lacks (e.g. dart/flutter for a Flutter repo), the
        # agent cannot reproduce or verify the failure locally, so its fix
        # loop produces low-value outcomes (no-diff 'already-satisfied',
        # OUT_OF_SCOPE on inference, ASK_USER blocks, crashes) that verify
        # nothing and burn the iteration budget. Detect it deterministically
        # and short-circuit to a mill-infra routing message (single deduped
        # ticket per repo+toolchain, gap_id ci_fix_missing_dart_toolchain)
        # pointing the operator to provision the toolchain; interim
        # verification is delegated to real CI via fetch_ci_logs.
        toolchain_outcome = self._handle_missing_toolchain(ticket, ctx, repo_dir)
        if toolchain_outcome is not None:
            return toolchain_outcome

        # --- Conflicting-PR backstop (before LLM agent) ---
        # A PR that conflicts with its target gets ZERO check runs from the
        # forge: GitHub cannot build a merge commit, so no `pull_request`
        # workflow fires. The ci-fix agent would then fix, push, and wait on
        # CI that is never going to report, spending its whole iteration
        # budget before the stage hard-blocks with "could not turn CI green
        # within its iteration budget" — a note that points at the tests
        # instead of at the conflict. Route to REBASING so the branch is
        # caught up first; CI resumes on its own once the PR is mergeable.
        conflict_outcome = self._reroute_when_pr_conflicting(ticket, ctx, branch)
        if conflict_outcome is not None:
            return conflict_outcome

        # --- Repeat-OOS suppression guard (before the LLM agent) ---
        # A pre-existing gate failure outside the ticket's diff that was
        # ALREADY diagnosed OUT_OF_SCOPE in a prior cycle is re-routed
        # straight into the deterministic OOS handling — re-consulting
        # origin/main and either closing (green) or re-parking on the reused
        # fix ticket (still red) — WITHOUT re-invoking the LLM agent.  A
        # changed check/annotation yields a new key, so a genuinely new
        # in-diff failure always reaches the agent.
        repeat_oos = self._suppress_repeat_oos(
            ticket, ctx, failing, failing_summary, repo_dir, branch, head_sha
        )
        if repeat_oos is not None:
            return repeat_oos

        # Agent phase: the ci-fix agent is ONE-SHOT — it fixes the failure
        # and pushes, then reports DONE (or FAILED/OUT_OF_SCOPE). It does NOT
        # wait for CI verification. The external FIXING_CI ⇄ IMPLEMENT_COMPLETE
        # polling loop handles iteration: on DONE the stage returns
        # IMPLEMENT_COMPLETE so the merge stage re-checks CI; if CI is still
        # failing, the ticket re-enters ci_fix with the new failure summary.
        log.info(
            "%s: CI failing — running ci-fix agent (owns fix/verify loop)",
            ticket.id,
        )
        return self._run_agent_and_finalize(
            ticket,
            ctx,
            repo_dir,
            branch,
            failing_summary,
            failing,
            alerts,
            changed_paths,
            head_sha,
            failing_run_urls=_failing_run_urls,
            failing_run_ids=_failing_run_ids,
        )

    def _resolve_clone_and_status(
        self, ticket: Ticket, ctx: StageContext
    ) -> Outcome | _FailingContext:
        """Run the guards, resolve the clone, and route on CI status.

        Returns an early ``Outcome`` for every non-failure path (guards
        failing → BLOCKED; transient/None/pending/success/unknown →
        IMPLEMENT_COMPLETE). When CI is genuinely failing, returns a
        ``_FailingContext`` carrying the data the later phases need.
        """
        s = ctx.settings

        # Guard: forge configured.
        if s.forge_kind == "none":
            return Outcome(State.BLOCKED, "forge not configured")
        try:
            github_token(s)  # surfaces a clear config error early
        except RuntimeError as e:
            return Outcome(State.BLOCKED, f"forge auth not configured: {e}")

        branch = ticket.branch or f"{s.branch_prefix}{ticket.id}"

        # Guard: workspace clone must exist.
        repo_dir = _workspace_repo_dir(ctx, ticket)
        if repo_dir is None:
            return Outcome(
                State.BLOCKED,
                "workspace clone is missing; cannot fix CI. "
                "Re-run implement to recreate the clone.",
            )

        # --- Rebase onto current main before scanning CI ---
        # A stale branch can carry a CI fingerprint from an already-fixed
        # upstream issue (e.g. a resolved PYSEC advisory).  Rebase onto
        # current main and force-push so the CI re-runs against the
        # latest base — the fresh run produces a different head SHA,
        # which feeds into the failure fingerprint and prevents the
        # consecutive-identical backstop from re-blocking a ticket whose
        # upstream issue has already been resolved.
        _target = target_branch_for(s, ctx.repo_config)
        _remote_url = _resolve_remote_url(s, ctx.repo_config)
        _token = github_push_token(s, repo_config=ctx.repo_config)
        try:
            _did_rebase = git_ops.try_rebase_onto(
                Path(repo_dir),
                _target,
                remote_url=_remote_url,
                token=_token,
            )
            if _did_rebase:
                _token = push_with_token_retry(
                    lambda t: git_ops.push(Path(repo_dir), branch, _remote_url, t),
                    _token,
                    s,
                    ctx.repo_config,
                    label=ticket.id,
                )
                log.info(
                    "%s: rebased onto %s and pushed before CI scan",
                    ticket.id,
                    _target,
                )
            else:
                log.warning(
                    "%s: rebase onto %s failed or was unnecessary",
                    ticket.id,
                    _target,
                )
                # The rebase may have failed because of a merge conflict.
                # Check the forge's PR state before proceeding — a merge
                # conflict makes CI-fixing impossible and causes infinite
                # retry loops if we proceed blindly.
                conflict_block = self._check_merge_conflict(
                    ticket, ctx, repo_dir, branch, _target
                )
                if conflict_block is not None:
                    return conflict_block
                log.warning(
                    "%s: rebase failure was not a merge conflict — "
                    "proceeding with existing branch HEAD",
                    ticket.id,
                )
        except Exception:
            log.warning(
                "%s: rebase step failed — proceeding with existing branch",
                ticket.id,
                exc_info=True,
            )

        # Fetch check status from the forge.
        try:
            status = get_forge(s, repo_config=ctx.repo_config).check_status(
                source_branch=branch, require_checks=True
            )
        except Exception as e:
            log.warning("%s: check_status failed (retry): %s", ticket.id, e)
            return Outcome(State.IMPLEMENT_COMPLETE)

        if status is None:
            # PR disappeared.
            return Outcome(State.IMPLEMENT_COMPLETE)

        conclusion = status.get("conclusion")

        if conclusion == "success":
            # CI turned green while we were waiting — re-poll; merge will
            # promote to HUMAN_MR_APPROVAL.
            #
            # Do NOT reset the hard cycle ceiling here. A flickering CI (a
            # repo with several workflows / re-runs) returns a momentary
            # "success" between failing cycles; resetting on that transient
            # green was exactly what let a runaway ci_fix loop survive ~200
            # cycles (the counter never reached the ceiling). The counter is
            # reset only on GENUINE forward progress — when merge advances the
            # ticket out of the CI gate to HUMAN_MR_APPROVAL (merge.py).
            #
            # Do reset the refresh counter, though: CI going green is genuine
            # forward progress, so a later, independent staleness can be
            # refreshed once more.
            _write_counter(
                ctx.service.workspace(ticket).artifacts_dir / _CI_REFRESH_COUNTER, 0
            )
            return Outcome(State.IMPLEMENT_COMPLETE)

        if conclusion in ("pending", None):
            # Not yet complete; re-poll from human_mr_approval.
            return Outcome(State.IMPLEMENT_COMPLETE)

        if conclusion != "failure":
            # Unknown conclusion — treat as pending, re-poll.
            return Outcome(State.IMPLEMENT_COMPLETE)

        # --- CI is failing → attempt fix ---
        failing = status.get("failing", [])
        (
            failing_summary,
            alerts,
            changed_paths,
            alerts_unreadable,
            head_sha,
            failing_run_ids,
            failing_run_urls,
        ) = self._build_failure_detail(ticket, ctx, branch, failing)
        # Persist the failure detail for observability.
        self._write_failing_summary_artifact(ctx, ticket, failing_summary, failing)

        # --- Transient failure re-trigger ---
        # Before dispatching to the ci-fix agent, classify the failure.
        # Transient infrastructure flakes get automatic workflow re-runs
        # (up to ci_transient_max_retries); deterministic failures (lint,
        # tests, dead-code, type errors, etc.) proceed directly to the
        # agent for root-cause fixing.  The identical-failure gate in
        # run() bounds repeated transient re-triggers.
        from .ci_transient import is_transient_ci_failure

        _CI_TRANSIENT_RETRY_COUNTER = "ci_transient_retry.txt"

        if s.ci_transient_max_retries > 0 and is_transient_ci_failure(failing_summary):
            artifacts_dir = ctx.service.workspace(ticket).artifacts_dir
            transient_counter = _read_counter(
                artifacts_dir / _CI_TRANSIENT_RETRY_COUNTER
            )
            if transient_counter < s.ci_transient_max_retries:
                if failing_run_ids:
                    try:
                        forge = get_forge(s, repo_config=ctx.repo_config)
                        for run_id in failing_run_ids:
                            try:
                                forge.rerun_workflow(run_id=run_id)
                            except Exception:
                                log.warning(
                                    "%s: rerun_workflow failed for run %s",
                                    ticket.id,
                                    run_id,
                                    exc_info=True,
                                )
                        log.info(
                            "%s: transient CI failure — re-ran %d "
                            "workflow(s) (attempt %d/%d)",
                            ticket.id,
                            len(failing_run_ids),
                            transient_counter + 1,
                            s.ci_transient_max_retries,
                        )
                    except Exception:
                        log.warning(
                            "%s: transient re-run failed",
                            ticket.id,
                            exc_info=True,
                        )
                else:
                    log.info(
                        "%s: transient CI failure but no run IDs — re-polling",
                        ticket.id,
                    )
                _write_counter(
                    artifacts_dir / _CI_TRANSIENT_RETRY_COUNTER,
                    transient_counter + 1,
                )
                return Outcome(State.IMPLEMENT_COMPLETE)

        return _FailingContext(
            repo_dir,
            branch,
            failing_summary,
            failing,
            alerts,
            changed_paths,
            alerts_unreadable,
            head_sha,
            failing_run_ids,
            failing_run_urls,
        )

    def _check_merge_conflict(
        self,
        ticket: Ticket,
        ctx: StageContext,
        repo_dir: str,
        branch: str,
        target: str,
    ) -> Outcome | None:
        """Instance wrapper delegating to the module-level
        :func:`_check_merge_conflict`.
        """
        return _check_merge_conflict(
            ticket,
            ctx,
            repo_dir,
            branch,
            target,
            _detect_merge_conflict=_detect_merge_conflict,
        )

    def _build_failure_detail(
        self,
        ticket: Ticket,
        ctx: StageContext,
        branch: str,
        failing: list[dict[str, Any]],
        compact: bool = False,
    ) -> tuple[str, list[dict[str, Any]], set[str], bool, str, list[int], list[str]]:
        """Instance wrapper delegating to the module-level
        :func:`_build_failure_detail`.
        """
        return _build_failure_detail(ticket, ctx, branch, failing, compact=compact)

    def _write_failing_summary_artifact(
        self,
        ctx: StageContext,
        ticket: Ticket,
        failing_summary: str,
        failing: list[dict[str, Any]],
    ) -> None:
        """Instance wrapper delegating to the module-level
        :func:`_write_failing_summary_artifact`.
        """
        _write_failing_summary_artifact(ctx, ticket, failing_summary, failing)

    def _check_consecutive_identical_failure(
        self,
        ticket: Ticket,
        ctx: StageContext,
        failing_summary: str,
        head_sha: str = "",
    ) -> Outcome | None:
        """Return ``Outcome(State.BLOCKED, ...)`` when the same CI failure
        fingerprint has repeated ``ci_fix_max_identical_failures`` times in a
        row without the agent making progress, or ``None`` when the stage
        should proceed to the agent phase.

        The fingerprint is read/written from the artifacts dir.  A separate
        counter file tracks how many times the *current* fingerprint has been
        seen consecutively; it is reset to zero whenever the fingerprint
        changes (or on first run). The counter now reflects only genuine
        agent attempts on the same failure — nothing pre-seeds it before the
        agent runs.

        Short-circuits to ``None`` when ``ci_fix_max_identical_failures == 0``
        (disabled).
        """
        s = ctx.settings

        # Disabled short-circuit.
        if s.ci_fix_max_identical_failures == 0:
            return None

        repo_id = ctx.repo_config.board_id if ctx.repo_config else ""
        current_fp = _ci_failure_fingerprint(failing_summary, repo_id, head_sha)
        artifacts = ctx.service.workspace(ticket).artifacts_dir
        fp_path = artifacts / _CI_FAILURE_FINGERPRINT
        counter_path = artifacts / _CI_IDENTICAL_FAILURE_COUNT

        try:
            stored_fp = fp_path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            stored_fp = ""

        if current_fp == stored_fp and stored_fp:
            # Same failure as last cycle — increment the consecutive counter.
            count = _read_counter(counter_path) + 1
            _write_counter(counter_path, count)
            if count >= s.ci_fix_max_identical_failures:
                # Transient external outages (registry / link-checker 5xx,
                # runner flakes) produce an identical fingerprint every cycle
                # because no diff can change them — yet they are self-clearing.
                # Escalating them to a hard BLOCK routes a transient upstream
                # outage to a human gate it will never satisfy.  Instead
                # re-trigger the failing workflow(s) server-side and re-poll
                # (auto-retry with backoff on the worker's CI cadence).  Gated
                # on ci_transient_max_retries so an operator who disabled
                # transient re-runs still gets the deterministic BLOCK.
                from .ci_transient import is_transient_ci_failure

                if s.ci_transient_max_retries > 0 and is_transient_ci_failure(
                    failing_summary
                ):
                    reran = self._rerun_failing_workflows(ticket, ctx, head_sha)
                    _write_counter(counter_path, 0)
                    try:
                        ctx.service.add_history_note(
                            ticket.id,
                            f"CI failure fingerprint ({current_fp}) repeated "
                            f"{count}× but classified transient (external 5xx / "
                            f"infra flake) — re-ran {reran} workflow(s) and "
                            "re-polling instead of blocking.",
                        )
                    except Exception:
                        log.warning(
                            "%s: failed to record transient re-run note",
                            ticket.id,
                        )
                    return Outcome(State.IMPLEMENT_COMPLETE)
                check_names = _extract_check_names(failing_summary)
                return Outcome(
                    State.BLOCKED,
                    f"Same CI failure fingerprint ({current_fp}) repeated "
                    f"{count} consecutive times without progress on: {check_names}. "
                    "Escalating to BLOCKED — the check is deterministically "
                    "failing; resuming will not help. Fix the underlying CI issue "
                    "instead.",
                )
            return None

        # Fingerprint changed (or first run) — reset the counter and store
        # the new fingerprint for the next cycle's comparison.
        _write_counter(counter_path, 0)
        fp_path.parent.mkdir(parents=True, exist_ok=True)
        fp_path.write_text(current_fp, encoding="utf-8")
        return None

    def _handle_repo_setting_block(
        self,
        ticket: Ticket,
        ctx: StageContext,
        failing: list[dict[str, Any]],
        failing_summary: str,
    ) -> Outcome | None:
        """BLOCK (and escalate once) when CI needs a GitHub repo setting on."""
        setting = classify_repo_setting_block(failing, failing_summary)
        if setting is None:
            return None
        repo = ""
        try:
            owner, name = _parse_owner_repo(
                _resolve_remote_url(ctx.settings, ctx.repo_config)
            )
            repo = f"{owner}/{name}"
        except Exception:
            repo = (ctx.repo_config.board_id if ctx.repo_config else "") or (
                ticket.board_id or "<owner>/<repo>"
            )
        log.warning(
            "%s: CI needs repo setting %r enabled on %s — BLOCKED without ci_fix",
            ticket.id,
            setting,
            repo,
        )
        escalate_repo_setting_block(ctx.settings, repo, setting, ticket.id)
        return Outcome(State.BLOCKED, repo_setting_block_note(repo, setting))

    def _handle_non_code_fixable_failure(
        self,
        ticket: Ticket,
        ctx: StageContext,
        failing: list[dict[str, Any]],
        failing_summary: str,
    ) -> Outcome | None:
        """Block non-code-fixable scanner failures without an opus fix loop.

        When EVERY failing check is a scanner/policy check requiring human
        remediation (secret-scan / gitleaks / license-scan), the ci-fix LLM
        loop cannot converge — no diff turns the check green.  Run a single
        cheap *deterministic* diagnostic (classify the finding and name the
        required human action) and return ``Outcome(State.BLOCKED, ...)``.

        Returns ``None`` when the failure is (at least partly) code-fixable,
        so the normal agent path runs.
        """
        if not is_non_code_fixable_failure(failing, failing_summary):
            return None
        klass = classify_ci_failure(failing, failing_summary)
        check_names = _extract_check_names(failing_summary)
        log.info(
            "%s: non-code-fixable CI failure (%s) — blocking for human "
            "remediation without running the ci-fix agent",
            ticket.id,
            check_names,
        )
        return Outcome(
            State.BLOCKED,
            f"CI failing on non-code-fixable check(s): {check_names}. "
            f"Root cause: {klass.root_cause}. "
            "This is a scanner/policy finding (secret-scan / gitleaks / "
            "license-scan) that requires HUMAN remediation — remove the "
            "offending secret from git history and rotate it (or resolve the "
            "license violation) — not a code edit the ci-fix agent can make. "
            "Skipping the automated fix loop to avoid burning LLM attempts on "
            "a structurally unfixable failure; resume once the finding is "
            "remediated.",
        )

    def _handle_missing_toolchain(
        self,
        ticket: Ticket,
        ctx: StageContext,
        repo_dir: str,
    ) -> Outcome | None:
        """Deterministic short-circuit when the repo needs a toolchain the
        ci-fix sandbox lacks (e.g. dart/flutter for a Flutter repo).

        The ci-fix agent's ``run_command`` executes inside the network-isolated
        implement sandbox, which provisions only Python tooling — it has no
        way to reproduce or verify a Flutter failure locally.  Without this
        gate the agent still runs its full fix loop and produces low-value
        outcomes (no-diff 'spec-already-satisfied' reports, OUT_OF_SCOPE
        verdicts resting on inference, ASK_USER blocks, or outright crashes)
        that verify nothing and burn the iteration budget.

        When the repo requires a binary the sandbox lacks, short-circuit
        BEFORE dispatching the agent: file a single deduped mill-infra
        routing ticket (one per repo+toolchain, deduped on the stable
        ``ci_fix_missing_dart_toolchain`` gap id) pointing the operator to
        provision the toolchain, and return ``Outcome(State.BLOCKED, ...)``
        with a deterministic note.  Interim verification is delegated to real
        CI via ``fetch_ci_logs(run_id=...)`` (which runs the real toolchain),
        never a local dart/flutter call.

        Returns ``None`` when the repo requires no absent toolchain, so the
        normal agent path runs.
        """
        required = _required_toolchain_binaries(repo_dir)
        if not required:
            return None
        missing = self._sandbox_missing_toolchain(ctx, Path(repo_dir), required)
        if not missing:
            return None
        return self._toolchain_missing_outcome(ticket, ctx, missing)

    def _sandbox_missing_toolchain(
        self,
        ctx: StageContext,
        repo_dir: Path,
        required: list[str],
    ) -> list[str]:
        """Probe the ci-fix sandbox for *required* binaries; return the absent ones.

        Runs a cheap ``command -v`` probe (no project install) inside the same
        sandbox image the ci-fix agent's ``run_command`` uses, so the check is
        exactly what the agent would experience.  If the probe itself fails
        (sandbox infrastructure down), return ``[]`` so the gate falls through
        to the normal agent path rather than inventing a toolchain gap.
        """
        s = ctx.settings
        image = ctx.repo_config.sandbox_image if ctx.repo_config else None
        probe = " ".join(
            f'command -v {t} >/dev/null 2>&1 || echo "MISSING:{t}"' for t in required
        )
        try:
            _code, output = sandbox.run(
                probe,
                repo_dir=repo_dir,
                settings=s,
                install_project=False,
                sandbox_image=image,
            )
        except Exception:
            log.warning(
                "ci_fix: sandbox toolchain probe failed — falling through to the "
                "agent path instead of asserting a toolchain gap",
                exc_info=True,
            )
            return []
        return [t for t in required if f"MISSING:{t}" in output]

    def _toolchain_missing_outcome(
        self,
        ticket: Ticket,
        ctx: StageContext,
        missing: list[str],
        gap_id: str | None = None,
    ) -> Outcome:
        """File the deduped mill-infra routing ticket and return the BLOCKED outcome.

        One mill-infra routing ticket per repo+toolchain: the report_issue
        dedup guard (exact-title match against non-terminal tickets) makes the
        filing idempotent across the many PR tickets that share the same
        repo-level toolchain gap, so this never spams.

        ``gap_id`` is the stable mill-infra gap id used as the dedup key,
        defaulting to :data:`_MISSING_TOOLCHAIN_GAP_ID` when not supplied (the
        deterministic stage-gate path). The agent path may pass the
        agent-supplied ``CiFixResult.gap_id`` when non-empty.
        """
        gap_id = (gap_id or "").strip() or _MISSING_TOOLCHAIN_GAP_ID
        tools = ", ".join(f"`{t}`" for t in missing)
        repo_label = (
            ctx.repo_config.board_id
            if ctx.repo_config and ctx.repo_config.board_id
            else ticket.id
        )
        title = f"ci_fix: {gap_id} — ci-fix sandbox lacks {tools} (repo {repo_label})"
        body = (
            f"## Mill-infra gap: {gap_id}\n\n"
            f"The ci-fix/implement sandbox for repo `{repo_label}` is "
            "network-isolated and provisions only Python tooling; it lacks the "
            f"toolchain binary/bins {tools} that this Flutter/Dart repo needs "
            "to reproduce or verify its failing CI check.\n\n"
            "**Operator action:** provision the matching toolchain in the "
            "ci-fix sandbox image, matching the CI version (e.g. Flutter "
            "3.47.2).\n\n"
            "**Interim behaviour:** the ci_fix stage short-circuits to this "
            "routing message instead of entering the futile fix loop (no "
            "no-diff 'already-satisfied' reports, no OUT_OF_SCOPE verdicts on "
            "inference, no ASK_USER blocks, no crashes). Verification is "
            "delegated to real CI via `fetch_ci_logs(run_id=...)` — which "
            "runs the real toolchain — never a local dart/flutter invocation.\n"
        )
        try:
            board_id = ctx.repo_config.board_id if ctx.repo_config else ""
            report_issue = make_report_issue_tool(
                ctx.settings, agent_name="ci_fix", board_id=board_id
            )
            report_issue(title, body, category="missing-tool")
        except Exception:
            log.warning(
                "%s: failed to file mill-infra toolchain-gap routing ticket",
                ticket.id,
                exc_info=True,
            )
        log.info(
            "%s: missing language toolchain (%s) in ci-fix sandbox — "
            "short-circuiting to mill-infra routing (gap %s)",
            ticket.id,
            tools,
            gap_id,
        )
        return Outcome(
            State.BLOCKED,
            f"CI failure needs a toolchain this ci-fix sandbox lacks. "
            f"Gap `{gap_id}`: the repo requires {tools}, but the sandbox has "
            "no such binary — the fix cannot be reproduced or verified "
            "locally. Skipped the automated fix loop (deterministic "
            "short-circuit; no no-diff/OUT_OF_SCOPE/ASK_USER verdict). A "
            f"mill-infra routing ticket was filed for repo `{repo_label}`. "
            "Operator: provision the toolchain (matching the CI version, e.g. "
            "Flutter 3.47.2) in the ci-fix sandbox image. Interim verification "
            "is delegated to real CI via `fetch_ci_logs(run_id=...)`. Resume "
            "once the toolchain is provisioned.",
        )

    def _check_total_attempt_cap(
        self,
        ticket: Ticket,
        ctx: StageContext,
        failing_summary: str,
    ) -> Outcome | None:
        """Enforce a hard per-ticket cap on total ci-fix agent invocations.

        Unlike :meth:`_check_consecutive_identical_failure` — whose
        fingerprint includes the branch HEAD sha and therefore RESETS every
        time the agent pushes a new commit — this counter increments on every
        agent invocation for the SAME set of failing checks, so a runaway loop
        that keeps producing fresh-but-still-failing pushes can no longer
        silently consume 6+ opus generations.  The counter resets when the
        failing check-name set changes (genuine forward progress).  Returns
        ``Outcome(State.BLOCKED, ...)`` once the cap is exceeded, else
        ``None``.  ``ci_fix_max_total_attempts == 0`` disables the gate.
        """
        s = ctx.settings
        if s.ci_fix_max_total_attempts == 0:
            return None

        artifacts = ctx.service.workspace(ticket).artifacts_dir
        counter_path = artifacts / _CI_TOTAL_ATTEMPT_COUNT
        checkset_path = artifacts / _CI_ATTEMPT_CHECKSET
        current_checkset = _extract_check_names(failing_summary)

        try:
            stored_checkset = checkset_path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            stored_checkset = ""

        if current_checkset != stored_checkset:
            # Failing check-set changed — genuine progress; reset the budget.
            _write_counter(counter_path, 0)
            checkset_path.parent.mkdir(parents=True, exist_ok=True)
            checkset_path.write_text(current_checkset, encoding="utf-8")

        count = _read_counter(counter_path) + 1
        _write_counter(counter_path, count)

        if count > s.ci_fix_max_total_attempts:
            return Outcome(
                State.BLOCKED,
                f"ci-fix reached its hard attempt cap "
                f"({s.ci_fix_max_total_attempts}) on: {current_checkset}. "
                f"The automated fix loop made {count - 1} attempt(s) without "
                "turning CI green; blocking to prevent unbounded LLM spend on "
                "a failure it cannot resolve. Fix the underlying CI issue and "
                "resume.",
            )
        return None

    def _rerun_failing_workflows(
        self, ticket: Ticket, ctx: StageContext, head_sha: str
    ) -> int:
        """Server-side re-run of every failing workflow run at *head_sha*.

        Returns the number of workflow runs successfully re-queued.  Used to
        auto-retry a transient / external failure (registry or link-checker
        5xx, runner flake) instead of hard-blocking on a repeated fingerprint;
        the failing run itself never turns green on its own, so a re-run is the
        only way to clear a self-clearing upstream outage.
        """
        if not head_sha:
            return 0
        reran = 0
        try:
            forge = get_forge(ctx.settings, repo_config=ctx.repo_config)
            for run in forge.list_workflow_runs(head_sha=head_sha):
                if run.get("conclusion") == "failure":
                    try:
                        if forge.rerun_workflow(run_id=run["id"]).get("rerun"):
                            reran += 1
                    except Exception:
                        log.warning(
                            "%s: rerun_workflow failed for run %s",
                            ticket.id,
                            run.get("id"),
                            exc_info=True,
                        )
        except Exception:
            log.warning(
                "%s: failed to list/rerun workflows for transient retry",
                ticket.id,
                exc_info=True,
            )
        return reran

    def _run_agent_and_finalize(
        self,
        ticket: Ticket,
        ctx: StageContext,
        repo_dir: str,
        branch: str,
        failing_summary: str,
        failing: list[dict[str, Any]],
        alerts: list[dict[str, Any]],
        changed_paths: set[str],
        head_sha: str = "",
        failing_run_urls: list[str] | None = None,
        failing_run_ids: list[int] | None = None,
    ) -> Outcome:
        """Reconcile, run the agent (one-shot), and route its verdict.

        The agent fixes and pushes, then reports DONE (fix pushed) or
        FAILED (could not fix). There is no internal CI verification —
        DONE → re-poll (merge stage re-checks CI), FAILED/crash → BLOCKED,
        OUT_OF_SCOPE → dependency fix.
        """
        s = ctx.settings

        # Reconcile with remote PR branch before running the agent so it
        # works from the latest remote state (includes any foreign commits).
        remote_url = _resolve_remote_url(s, ctx.repo_config)
        token = github_push_token(s, repo_config=ctx.repo_config)
        reconciled = git_ops.reconcile_with_remote_pr(
            Path(repo_dir), remote_url, branch, token
        )
        if reconciled is git_ops.ReconcileResult.DIVERGED:
            return Outcome(
                State.BLOCKED,
                "PR branch diverged from the workspace clone (a human likely pushed to "
                "it) — manual reconciliation required. The mill refuses to "
                "force-push here: push_with_lease cannot protect this case "
                "because reconcile's own fetch already advanced the tracking "
                "ref to the foreign commit, so a lease push would pass its "
                "compare-and-swap and SILENTLY OVERWRITE that commit.",
            )
        if reconciled is git_ops.ReconcileResult.UNAVAILABLE:
            log.warning(
                "%s: could not reach the remote PR branch to reconcile — "
                "proceeding; push_with_lease backstops a stale push",
                ticket.id,
            )

        # Deterministic formatter-only pre-pass: when the ONLY failing CI
        # signature is `ruff format --check` reporting files-would-be-
        # reformatted, run the repo formatter, commit and push it without
        # spending an LLM cycle. This unblocks the common single-file
        # reformat failure that otherwise burns all cross-stage cycles. Falls
        # through to the agent when the signature is not formatter-only or the
        # deterministic pass could not produce a fix.
        formatter_outcome = self._try_deterministic_formatter_pass(
            ticket, ctx, repo_dir, branch, failing_summary, failing
        )
        if formatter_outcome is not None:
            return formatter_outcome

        # Deterministic uv-audit / pip-audit pre-pass: a CVE flagged in a
        # (transitive) dependency is fixed by `uv lock --upgrade-package`,
        # no agent turn needed. Returns None to fall through to the agent
        # when there is no audit signature, the bump failed, or another
        # failing step remains after the bump.
        audit_outcome = self._try_deterministic_audit_pass(
            ticket, ctx, repo_dir, branch, failing_summary, failing, failing_run_ids
        )
        if audit_outcome is not None:
            return audit_outcome

        # Deterministic linkcheck-exclude pre-pass: a linkcheck job failing
        # ONLY on external-host connection/timeout errors is a self-clearing
        # upstream flake — append a documented per-URL ``--exclude`` to the
        # ci.yml linkcheck job instead of an ad-hoc 'exclude' vs
        # 'out-of-scope close' decision. No agent turn. Falls through to the
        # agent when the ci.yml linkcheck exclusion list cannot be safely
        # extended (the out-of-scope spawn still proposes the entry).
        linkcheck_outcome = self._try_deterministic_linkcheck_exclude_pass(
            ticket, ctx, repo_dir, branch, failing_summary, failing
        )
        if linkcheck_outcome is not None:
            return linkcheck_outcome

        # Hard per-ticket cap on total agent invocations for the same failing
        # check-set.  Checked here — after the deterministic formatter pass, so
        # a cheap non-LLM fix does not consume the budget — and immediately
        # before the (opus) agent runs, so no single CI failure can silently
        # loop the model past the cap.
        cap_outcome = self._check_total_attempt_cap(ticket, ctx, failing_summary)
        if cap_outcome is not None:
            return cap_outcome

        # Deterministic self-introduced-gate check: when the failing step's
        # ``run:`` command was ADDED by this ticket's own workflow diff, the
        # debt the new gate reports is part of this ticket. Tell the agent
        # up front, and never accept an OUT_OF_SCOPE verdict for it below.
        self_gate_cmds = self_introduced_gate_commands(
            failing_summary, repo_dir, target_branch_for(s, ctx.repo_config)
        )
        agent_summary = (
            f"{self_introduced_gate_hint(self_gate_cmds)}\n{failing_summary}"
            if self_gate_cmds
            else failing_summary
        )

        result = self._invoke_agent(ticket, ctx, repo_dir, branch, agent_summary)

        # Write the per-cycle ci_fix.md artifact and an informative
        # history note (both best-effort) so the ticket history surfaces
        # what the agent saw and what it did.
        self._write_ci_fix_artifact(ctx, ticket, failing_summary, result)
        self._add_ci_fix_history_note(ctx, ticket, failing_summary, result)

        if result is not None and result.status == "DONE":
            _emit_ci_fix_resolved_event(ticket, ctx, failing, failing_summary, result)
            return self._finalize_success(ticket, ctx, repo_dir, branch)

        if result is not None and result.status == "OUT_OF_SCOPE":
            if self_gate_cmds:
                return self._reject_self_introduced_gate(ticket, ctx, self_gate_cmds)
            return self._handle_out_of_scope(
                ticket,
                ctx,
                branch,
                result,
                failing_summary,
                head_sha,
                repo_dir,
                failing,
            )

        if result is not None and result.status == "TOOLCHAIN_MISSING":
            # The agent could not reproduce/verify the failure because the
            # repo's language toolchain is absent from the sandbox. Route to
            # the same deterministic mill-infra short-circuit as the stage
            # gate — never an OUT_OF_SCOPE dependency spawn, an ASK_USER block,
            # or a no-diff 'already-satisfied' report.
            missing = (
                [result.toolchain]
                if result.toolchain
                else _required_toolchain_binaries(repo_dir) or ["toolchain"]
            )
            # The agent-supplied gap id (CiFixResult.gap_id) drives dedup
            # when the agent populated it; fall back to the stable mill-infra
            # constant when empty/whitespace.
            return self._toolchain_missing_outcome(
                ticket, ctx, missing, result.gap_id.strip() or None
            )

        # FAILED, or None on crash — the agent could not turn CI green within
        # its iteration budget (or hit an unrecoverable error). Block so a
        # human can intervene; resume re-enters from human_mr_approval.
        #
        # When the agent timed out (wall-clock), produce a diagnostic note
        # with the failing check(s) and elapsed time so the operator can
        # understand what CI check was being worked on, rather than a bare
        # "timed out after 2400s" from the worker.
        # The agent exhausted its tool-call budget mid-investigation. A
        # finalized checkpoint was written, so a resume continues from the
        # last completed step instead of restarting. Block-as-resumable: the
        # note matches ``blocked_auto_resume_patterns`` ("— resumable") so
        # the ticket returns to READY and the next ci_fix pass picks up the
        # checkpoint. The per-ticket total-attempt cap
        # (``_check_total_attempt_cap``) still backstops a genuinely looping
        # agent that never converges.
        if result is None and self._last_agent_budget_capped:
            check_names = _extract_check_names(failing_summary)
            cap = effective_coordinator_max_tool_calls(s, ticket)
            override = getattr(ticket, "coordinator_max_tool_calls_override", None)
            cap_note = f" (effective tool-call cap {cap}"
            cap_note += (
                f", per-ticket override {override})" if override is not None else ")"
            )
            return Outcome(
                State.BLOCKED,
                "ci-fix agent budget cap — resumable (move to READY): the "
                f"agent exhausted its tool-call budget while working on: "
                f"{check_names}.{cap_note} A checkpoint of completed steps was "
                "saved; the next pass resumes from there rather than restarting.",
            )

        if result is None and self._last_agent_timed_out:
            check_names = _extract_check_names(failing_summary)
            timeout_log_url = failing_run_urls[0] if failing_run_urls else None
            url_part = f" Log: {timeout_log_url}" if timeout_log_url else ""
            timeout_note = (
                f"ci-fix agent timed out after {self._last_agent_timeout_elapsed:.0f}s "
                f"while working on: {check_names}.{url_part} "
                "The agent did not produce a result before its wall-clock budget "
                "was exhausted — it may be stuck in an analysis loop or the CI "
                "failure requires a more complex fix than the agent can apply "
                "within the time budget. Resume-blocked to retry."
            )
            recovered = self._ci_recovered_before_block(ticket, ctx, branch)
            if recovered is not None:
                return recovered
            return Outcome(State.BLOCKED, timeout_note)

        # Before emitting the generic message, check whether CodeQL code-
        # scanning is the blocker and, when it is, produce a specific note
        # naming every gating alert and explaining why the auto-solver
        # abstained.
        artifacts_dir = ctx.service.workspace(ticket).artifacts_dir
        verdicts: list[dict[str, Any]] | None = None
        try:
            import json as _json

            vp = artifacts_dir / _CODQL_FP_TRIAGE_VERDICTS
            if vp.exists():
                verdicts = _json.loads(vp.read_text(encoding="utf-8"))
        except Exception:
            pass  # best-effort verdicts read; missing/unparseable file means no verdicts

        codeql_note = _codeql_block_note(failing, alerts, changed_paths, verdicts)
        if codeql_note is not None:
            return Outcome(State.BLOCKED, codeql_note)

        check_names = _extract_check_names(failing_summary)
        budget_log_url = failing_run_urls[0] if failing_run_urls else None
        verdict_part = ""
        if result is not None and result.summary:
            verdict_part = f" Agent verdict: {result.summary}"
        url_part = f" Log: {budget_log_url}" if budget_log_url else ""
        artifact_path = ctx.service.workspace(ticket).artifacts_dir / "ci_fix.md"
        artifact_part = (
            f" See {artifact_path} for the agent's last cycle detail."
            if artifact_path.exists()
            else ""
        )
        recovered = self._ci_recovered_before_block(ticket, ctx, branch)
        if recovered is not None:
            return recovered
        return Outcome(
            State.BLOCKED,
            f"ci fix agent could not turn CI green within its iteration budget "
            f"on: {check_names}.{url_part}{verdict_part}{artifact_part} "
            "Manual intervention required — resume-blocked to retry from "
            "human_mr_approval.",
        )

    def _try_deterministic_formatter_pass(
        self,
        ticket: Ticket,
        ctx: StageContext,
        repo_dir: str,
        branch: str,
        failing_summary: str,
        failing: list[dict[str, Any]],
    ) -> Outcome | None:
        """Deterministically fix a formatter-only CI failure without the LLM.

        When the failing CI signature is *exclusively* ``ruff format --check``
        reporting files-would-be-reformatted, run ``ruff format`` on the
        workspace and — if it produced changes — commit and push them,
        returning to IMPLEMENT_COMPLETE so the merge stage re-verifies CI.
        This unblocks the common single-file-reformat failure that would
        otherwise burn every cross-stage ci-fix cycle on the LLM agent.

        Returns an ``Outcome`` when the deterministic pass pushed a fix
        (short-circuiting the agent), or ``None`` to fall through to the LLM
        agent — either because the signature is not formatter-only, ruff is
        unavailable / failed, or the formatter produced no changes (a second
        run would not help, so the failure is not really a stale format diff).
        """
        if not is_formatter_only_failure(failing, failing_summary):
            return None
        repo = Path(repo_dir)
        log.info(
            "%s: formatter-only CI failure detected — running deterministic "
            "`ruff format` pass before the ci-fix agent",
            ticket.id,
        )
        try:
            # `ruff` is resolved from PATH deliberately — the workspace runs
            # the same pinned ruff CI uses (S607 narrow: fixed argv, no shell,
            # no user input).
            proc = subprocess.run(
                ["ruff", "format", "."],  # noqa: S607
                cwd=repo_dir,
                check=False,
                capture_output=True,
                timeout=300,
            )
        except OSError, subprocess.SubprocessError:
            log.warning(
                "%s: deterministic `ruff format` pass could not run — falling "
                "through to ci-fix agent",
                ticket.id,
                exc_info=True,
            )
            return None
        if proc.returncode != 0:
            log.warning(
                "%s: `ruff format` exited %d — falling through to ci-fix agent",
                ticket.id,
                proc.returncode,
            )
            return None
        if not git_ops.has_changes(repo):
            # The formatter changed nothing — the tree is already
            # formatter-clean (a stale failure, or ruff's local config
            # differs from CI's). Re-running it will not help, so hand off to
            # the agent rather than pushing a no-op.
            log.info(
                "%s: deterministic `ruff format` produced no changes — falling "
                "through to ci-fix agent",
                ticket.id,
            )
            return None

        remote_url = _resolve_remote_url(ctx.settings, ctx.repo_config)
        token = github_push_token(ctx.settings, repo_config=ctx.repo_config)
        try:
            git_ops.commit_all(repo, "style: apply ruff format (automated ci-fix)")
            git_ops.push_with_lease(repo, branch, remote_url, token)
        except subprocess.SubprocessError:
            log.warning(
                "%s: deterministic formatter commit/push failed — falling "
                "through to ci-fix agent",
                ticket.id,
                exc_info=True,
            )
            return None

        try:
            ctx.service.add_history_note(
                ticket.id,
                "**CI Fix Cycle**\n\n"
                "Formatter-only CI failure detected; applied `ruff format` "
                "deterministically (no LLM cycle) and pushed the reformat.",
            )
        except Exception:
            log.exception(
                "%s: failed to write deterministic-formatter history note",
                ticket.id,
            )
        log.info(
            "%s: deterministic `ruff format` pushed — returning to merge poll",
            ticket.id,
        )
        return self._finalize_success(ticket, ctx, repo_dir, branch)

    def _try_deterministic_audit_pass(
        self,
        ticket: Ticket,
        ctx: StageContext,
        repo_dir: str,
        branch: str,
        failing_summary: str,
        failing: list[dict[str, Any]],
        failing_run_ids: list[int] | None,
    ) -> Outcome | None:
        """Remediate a uv-audit / pip-audit CVE gate by a lock bump, no LLM.

        Parses the failing runs' (failing-step) logs for the audit signature
        (``<pkg> <version> … GHSA-…``), runs ``uv lock --upgrade-package``
        for each flagged package plus ``uv lock --check`` and
        ``uv sync --frozen --group dev``, then commits and pushes the lock
        with the standard remediation note. The change is lockfile-only, so
        no doc agent is involved.

        Returns ``IMPLEMENT_COMPLETE`` (via ``_finalize_success``) only when
        the audit gate was the SOLE failing step; when another step is still
        failing the bump is pushed but ``None`` is returned so the agent
        handles the remaining failure — the ticket is never closed as fixed
        by a dependency bump alone. ``None`` too when there is no audit
        signature or the bump could not be applied.
        """
        logs = ""
        if failing_run_ids:
            try:
                forge = get_forge(ctx.settings, repo_config=ctx.repo_config)
                logs = "\n".join(
                    forge.fetch_workflow_job_logs(run_id=rid) or ""
                    for rid in failing_run_ids
                )
            except Exception:
                log.warning(
                    "%s: audit pre-pass could not fetch job logs",
                    ticket.id,
                    exc_info=True,
                )
        plan = ci_fix_audit.parse_audit_failure(f"{failing_summary}\n{logs}")
        if plan is None:
            return None
        repo = Path(repo_dir)
        log.info(
            "%s: dependency-audit CVE gate detected (%s in %s) — running "
            "deterministic `uv lock --upgrade-package` before the ci-fix agent",
            ticket.id,
            ", ".join(plan.advisories),
            ", ".join(plan.packages),
        )
        if not ci_fix_audit.apply_upgrade(repo_dir, plan) or not git_ops.has_changes(
            repo
        ):
            log.info(
                "%s: audit lock bump failed or changed nothing — falling "
                "through to ci-fix agent",
                ticket.id,
            )
            # Leave the agent a clean tree, not a half-applied bump.
            subprocess.run(
                ["git", "checkout", "--", "."],  # noqa: S607
                cwd=repo_dir,
                check=False,
                capture_output=True,
            )
            return None

        note = ci_fix_audit.audit_note(plan)
        remote_url = _resolve_remote_url(ctx.settings, ctx.repo_config)
        token = github_push_token(ctx.settings, repo_config=ctx.repo_config)
        try:
            git_ops.commit_all(
                repo,
                f"fix(deps): bump {', '.join(plan.packages)} for "
                f"{', '.join(plan.advisories)} (automated ci-fix)\n\n{note}",
            )
            git_ops.push_with_lease(repo, branch, remote_url, token)
        except subprocess.SubprocessError:
            log.warning(
                "%s: audit lock-bump commit/push failed — falling through to "
                "ci-fix agent",
                ticket.id,
                exc_info=True,
            )
            return None

        only_audit = ci_fix_audit.audit_is_only_failure(logs, failing)
        history = f"**CI Fix Cycle**\n\n{note}"
        if not only_audit:
            history += (
                "\n\nAnother failing step remains besides the audit gate — "
                "handing it to the ci-fix agent (not closed by the bump)."
            )
        try:
            ctx.service.add_history_note(ticket.id, history)
        except Exception:
            log.exception("%s: failed to write audit-remediation note", ticket.id)
        if not only_audit:
            return None
        return self._finalize_success(ticket, ctx, repo_dir, branch)

    def _try_deterministic_linkcheck_exclude_pass(
        self,
        ticket: Ticket,
        ctx: StageContext,
        repo_dir: str,
        branch: str,
        failing_summary: str,
        failing: list[dict[str, Any]],
    ) -> Outcome | None:
        """Deterministically exclude flaky external hosts from the linkcheck job.

        When the ONLY failing check is the linkcheck job reporting
        external-host connection/timeout errors (lychee ``[ERR]`` network
        error / ``[TIMEOUT]``) that survived transient re-runs — a
        self-clearing upstream flake, NOT a broken link — append a documented
        per-URL ``--exclude`` to the ci.yml linkcheck job's existing
        exclusion list and push it, without spending an LLM cycle.  This is
        the deterministic rule for the ad-hoc 'exclude' vs 'out-of-scope
        close' split that stalled robotsix-standards linkcheck flakes for
        hours (bd00 → PR #501 exclude; f199 → empty-diff close).

        Returns ``Outcome`` when the deterministic pass pushed the exclusion
        (short-circuiting the agent), or ``None`` to fall through — either
        because the failure is not a linkcheck-only network flake, or the
        ci.yml linkcheck job's exclusion list could not be safely located
        (the caller then falls back to the out-of-scope lychee suggestion).
        """
        # Only when EVERY failing check is the linkcheck job — never sneak a
        # workflow edit in while a real failure is still failing elsewhere.
        if not failing or not all(
            _is_linkcheck_check_name(chk.get("name", "")) for chk in failing
        ):
            return None
        from .ci_transient import (
            append_ci_linkcheck_excludes,
            extract_lychee_failing_urls,
            is_transient_lychee_network_failure,
        )

        if not is_transient_lychee_network_failure(failing_summary):
            return None
        urls = extract_lychee_failing_urls(failing_summary)
        if not urls:
            return None
        ci_yml = Path(repo_dir) / ".github" / "workflows" / "ci.yml"
        if not ci_yml.is_file():
            return None
        try:
            text = ci_yml.read_text(encoding="utf-8")
        except OSError:
            log.warning(
                "%s: could not read ci.yml for deterministic linkcheck exclude",
                ticket.id,
                exc_info=True,
            )
            return None
        new_text, appended = append_ci_linkcheck_excludes(text, urls)
        if not appended or new_text == text:
            return None
        try:
            ci_yml.write_text(new_text, encoding="utf-8")
        except OSError:
            log.warning(
                "%s: could not write ci.yml for deterministic linkcheck exclude",
                ticket.id,
                exc_info=True,
            )
            return None

        repo = Path(repo_dir)
        if not git_ops.has_changes(repo):
            return None
        remote_url = _resolve_remote_url(ctx.settings, ctx.repo_config)
        token = github_push_token(ctx.settings, repo_config=ctx.repo_config)
        joined = ", ".join(f"`{u}`" for u in urls)
        try:
            git_ops.commit_all(
                repo,
                "ci: exclude flaky external linkcheck host(s) from ci.yml "
                "(automated ci-fix)",
            )
            git_ops.push_with_lease(repo, branch, remote_url, token)
        except subprocess.SubprocessError:
            log.warning(
                "%s: deterministic linkcheck-exclude commit/push failed — "
                "falling through to ci-fix agent",
                ticket.id,
                exc_info=True,
            )
            return None
        try:
            ctx.service.add_history_note(
                ticket.id,
                "**CI Fix Cycle**\n\n"
                "Linkcheck job failed only on external-host connection/timeout "
                "errors; deterministically appended per-URL `--exclude` entries "
                f"for: {joined} to the ci.yml linkcheck job (no LLM cycle).",
            )
        except Exception:
            log.exception(
                "%s: failed to write deterministic linkcheck-exclude history note",
                ticket.id,
            )
        log.info(
            "%s: deterministic linkcheck exclude pushed for %s — returning "
            "to merge poll",
            ticket.id,
            joined,
        )
        return self._finalize_success(ticket, ctx, repo_dir, branch)

    def _ci_recovered_before_block(
        self,
        ticket: Ticket,
        ctx: StageContext,
        branch: str,
    ) -> Outcome | None:
        """Re-read the current head's CI conclusion before emitting BLOCKED.

        The agent may have already pushed a fix that turned CI green (or
        that is still running) even though it exhausted its wall-clock or
        iteration budget without observing the green itself. Blocking in
        that case forces needless manual intervention, so re-probe the
        forge for the branch's current CI conclusion and, when it is
        ``success`` or ``pending``/unknown, return to the merge poll
        (``IMPLEMENT_COMPLETE``) instead of blocking.

        Returns an ``Outcome(State.IMPLEMENT_COMPLETE)`` when CI is no longer
        failing, or ``None`` when the caller should proceed to BLOCKED.
        """
        try:
            status = get_forge(ctx.settings, repo_config=ctx.repo_config).check_status(
                source_branch=branch, require_checks=True
            )
        except Exception as e:
            log.warning(
                "%s: pre-block CI re-check failed (proceeding to BLOCKED): %s",
                ticket.id,
                e,
            )
            return None

        if status is None:
            # PR disappeared — nothing to block on; re-poll.
            return Outcome(State.IMPLEMENT_COMPLETE)

        conclusion = status.get("conclusion")
        if conclusion != "failure":
            # success / pending / None / unknown — CI is not (currently)
            # failing on the head the agent last pushed. Do not block; return
            # to the merge poll so the CI wait loop re-evaluates.
            log.info(
                "%s: CI no longer failing (conclusion=%r) at block time — "
                "returning to merge poll instead of BLOCKED",
                ticket.id,
                conclusion,
            )
            return Outcome(State.IMPLEMENT_COMPLETE)

        return None

    def _write_ci_fix_artifact(
        self,
        ctx: StageContext,
        ticket: Ticket,
        failing_summary: str,
        result: CiFixResult | None,
    ) -> None:
        """Write the per-cycle ``ci_fix.md`` artifact and append to history.

        Writes the latest cycle detail to ``ci_fix.md`` (overwrite) and
        appends a compacted entry to ``ci_fix_history.md`` so that
        subsequent ci_fix runs can see what was already tried.  The
        history file is appended to with a single write call (never a
        read-modify-write, which would race concurrent writers) and is
        trimmed to the most recent ``_CI_FIX_HISTORY_MAX_ENTRIES``
        attempts so it does not grow unboundedly per ticket.
        Best-effort only.
        """
        try:
            parts: list[str] = []
            parts.append("# CI Fix Cycle\n")
            parts.append("## Detected Failure\n")
            parts.append(failing_summary.strip() or "(no detail available)")
            parts.append("\n")
            if result is not None:
                parts.append("## Agent Recap\n")
                parts.append(f"**Verdict:** {result.status}\n")
                if result.summary:
                    parts.append(result.summary)
            else:
                parts.append("## Agent Recap\n")
                parts.append("The ci-fix agent crashed before producing a result.")
            artifacts_dir = ctx.service.workspace(ticket).artifacts_dir
            path = artifacts_dir / "ci_fix.md"
            _write_text(path, "\n".join(parts))

            # Append a compacted entry to the persistent history file so
            # the next ci_fix run knows what was already attempted.
            history_path = artifacts_dir / "ci_fix_history.md"
            entry_lines: list[str] = []
            entry_lines.append("## Attempt\n")
            entry_lines.append(
                "**Failure:** " + (failing_summary.strip()[:200] or "(no detail)")
            )
            if result is not None:
                entry_lines.append(f"**Verdict:** {result.status}")
                if result.summary:
                    # Truncate long summaries to keep the history compact.
                    summary = result.summary.strip()
                    if len(summary) > 500:
                        summary = summary[:500] + "…"
                    entry_lines.append(summary)
            else:
                entry_lines.append("**Verdict:** CRASH")
                # Surface the underlying crash (type + message) into the
                # history entry so the next ci_fix run sees why the prior
                # attempt died instead of a bare "CRASH".
                crash_detail = self._last_agent_crash_detail
                if crash_detail:
                    entry_lines.append(f"**Crash:** {crash_detail}")
            entry_lines.append("")  # blank separator
            # Append-only write: open in append mode and write the entry in a
            # single write call.  A read-modify-write (read whole file, then
            # rewrite ``existing + entry``) races with any concurrent writer
            # and silently drops entries — the operator directive (open mode
            # ``a``, single write call) removes that race.  The header is
            # emitted only on first creation.
            history_path.parent.mkdir(parents=True, exist_ok=True)
            payload = "\n".join(entry_lines)
            if not history_path.exists():
                payload = "# CI Fix Attempt History\n\n" + payload
            with open(history_path, "a", encoding="utf-8") as f:
                f.write(payload)
            # Keep the history bounded: drop all but the most recent
            # entries so the file cannot grow unboundedly per ticket.
            _trim_ci_fix_history(history_path, _CI_FIX_HISTORY_MAX_ENTRIES)
        except Exception:
            log.exception("%s: failed to write ci_fix.md artifact", ticket.id)

    def _add_ci_fix_history_note(
        self,
        ctx: StageContext,
        ticket: Ticket,
        failing_summary: str,
        result: CiFixResult | None,
    ) -> None:
        """Record one informative history note per ci-fix cycle.

        Contains the detected failure detail and the agent's recap. The
        raw job-log window is dropped from the note — it belongs to the
        agent prompt and the ci_fix.md artifact, and inlining it made a
        single note ~17KB (a ticket with 9 ci-fix cycles served a >100KB
        history that blew every reader's token budget; 2026-09-06).
        Best-effort: a failure to write the note is logged, not raised.
        """
        try:
            detail = failing_summary.strip() or "(no detail available)"
            marker = "**Job logs:**"
            idx = detail.find(marker)
            if idx != -1:
                detail = (
                    detail[:idx].rstrip()
                    + "\n\n_(job logs omitted — see the ci_fix.md artifact)_"
                )
            lines: list[str] = []
            lines.append("**CI Fix Cycle**\n")
            lines.append("### Detected Failure\n")
            lines.append(detail)
            if result is not None:
                lines.append("\n### Agent Result\n")
                lines.append(f"**Verdict:** {result.status}")
                if result.summary:
                    lines.append(result.summary)
            else:
                lines.append("\n### Agent Result\n")
                lines.append("The ci-fix agent crashed before producing a result.")
            ctx.service.add_history_note(ticket.id, "\n".join(lines))
        except Exception:
            log.exception("%s: failed to write ci-fix history note", ticket.id)

    def _invoke_agent(
        self,
        ticket: Ticket,
        ctx: StageContext,
        repo_dir: str,
        branch: str,
        failing_summary: str,
    ) -> CiFixResult | None:
        """Run the ci-fix agent inside the ticket span.

        Returns the full :class:`CiFixResult` so the caller can route on
        the agent's status (DONE / FAILED / OUT_OF_SCOPE), or ``None`` when
        the agent crashes (treated as a failure by the caller).

        The agent call is wrapped with a wall-clock timeout
        (``ci_fix_agent_timeout_seconds``) so it fails with a diagnostic
        before the worker's generic ``stage_timeout_seconds`` kills the
        entire stage silently.
        """
        s = ctx.settings
        self._last_agent_timed_out = False
        self._last_agent_timeout_elapsed = 0.0
        self._last_agent_crash_detail = None
        self._last_agent_budget_capped = False
        # The agent is one-shot (no CI waiting), so the timeout covers
        # only the LLM/edit/push work.
        timeout_s = s.ci_fix_agent_timeout_effective
        # Budget-cap checkpoint handles persisted across the try so the
        # exception path can finalize it (resumable) and the success path
        # can clear it.
        ws = None
        checkpoint: CiFixCheckpoint | None = None
        try:
            # ci_fix is traced=False, so wrap the LLM agent in the
            # ticket's Langfuse session (session.id = ticket.id) — same
            # reason as the rebase agent: keep its cost/traces attributed
            # to the ticket instead of an orphan root trace.
            with tracing.start_ticket_root_span(ticket.id, "ci_fix"):
                ci_fix_memory_path = s.memory_file_for(
                    "ci_fix", ctx.memory_board_id(ticket)
                )
                memory_text = load_memory(
                    ci_fix_memory_path, max_chars=s.max_memory_chars
                )

                # --- budget-cap checkpoint ------------------------------
                # Resume from a prior pass's finalized checkpoint (if any)
                # so broad CI investigations continue from the last
                # completed step instead of restarting; then start a fresh
                # checkpoint for this pass.  A resume note matching
                # ``agent budget cap — resumable (move to READY)`` is what
                # brought the ticket back to READY.
                ws = ctx.service.workspace(ticket)
                resume_history: list[Any] | None = None
                prior_checkpoint = load_ci_fix_checkpoint(ws)
                if prior_checkpoint is not None:
                    resume_history = build_ci_fix_checkpoint_resume_history(
                        prior_checkpoint
                    )
                    log.info(
                        "%s: resuming ci_fix from budget-cap checkpoint "
                        "(%d prior step(s))",
                        ticket.id,
                        len(prior_checkpoint.steps),
                    )
                clear_ci_fix_checkpoint(ws)
                checkpoint = CiFixCheckpoint(
                    ws=ws,
                    ticket_id=ticket.id,
                    failing_summary=failing_summary,
                    memory=memory_text,
                    previous_attempts=_load_ci_fix_history(ctx, ticket),
                    max_tool_calls=effective_coordinator_max_tool_calls(s, ticket),
                )

                # Pass the per-repo remote_url and token so the agent's
                # bridged git tools can drive fetch + push host-side.
                # The token provider is called at each git operation so
                # a long-running agent session always gets a fresh token.
                remote_url = _resolve_remote_url(s, ctx.repo_config)
                target = target_branch_for(s, ctx.repo_config)

                def _token_provider() -> str | None:
                    """Return a fresh GitHub push token for the agent session."""
                    return github_push_token(s, repo_config=ctx.repo_config)

                def _token_cache_clear() -> None:
                    """Invalidate the cached GitHub token so the next call refreshes."""
                    invalidate_github_token(s, repo_config=ctx.repo_config)

                def _run() -> CiFixResult:
                    """Invoke the CI-fix agent for this branch and return its result."""
                    return run_ci_fix_agent(
                        settings=s,
                        repo_dir=repo_dir,
                        branch=branch,
                        failing_summary=failing_summary,
                        memory=memory_text,
                        previous_attempts=_load_ci_fix_history(ctx, ticket),
                        ticket_id=ticket.id,
                        board_id=ctx.repo_config.board_id if ctx.repo_config else "",
                        target=target,
                        remote_url=remote_url,
                        token_provider=_token_provider,
                        token_cache_clear=_token_cache_clear,
                        ci_log_fetch_fn=self._make_ci_log_fetch_fn(ctx, branch),
                        sandbox_image=ctx.repo_config.sandbox_image
                        if ctx.repo_config
                        else None,
                        checkpoint=checkpoint,
                        resume_history=resume_history,
                    )

                if timeout_s > 0:
                    executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
                    ctx_vars = contextvars.copy_context()
                    start = time.monotonic()
                    try:
                        future = executor.submit(ctx_vars.run, _run)
                        try:
                            result = future.result(timeout=timeout_s)
                        except concurrent.futures.TimeoutError:
                            future.cancel()
                            elapsed = time.monotonic() - start
                            self._last_agent_timed_out = True
                            self._last_agent_timeout_elapsed = elapsed
                            log.error(
                                "%s: ci-fix agent timed out after %.0fs "
                                "(timeout=%ds) — failing check(s): %s",
                                ticket.id,
                                elapsed,
                                timeout_s,
                                _extract_check_names(failing_summary),
                            )
                            return None
                    finally:
                        executor.shutdown(wait=False)
                else:
                    result = _run()

                if result.updated_memory:
                    persist_memory(ci_fix_memory_path, result.updated_memory)
            # The pass completed within budget — the per-pass checkpoint is
            # no longer a resume point.  (On a budget cap the exception path
            # below keeps the finalized checkpoint.)
            if ws is not None:
                clear_ci_fix_checkpoint(ws)
        except Exception as e:
            # A tool-call / request budget cap is operationally resumable:
            # finalize the checkpoint (if not already finalized at the
            # boundary) so the next pass continues from the last completed
            # step, and flag it so the caller emits a resumable BLOCKED note.
            if _is_budget_cap_error(e):
                self._last_agent_budget_capped = True
                if checkpoint is not None:
                    try:
                        checkpoint.finalize(Path(repo_dir))
                    except Exception:
                        log.warning(
                            "%s: failed to finalize ci_fix checkpoint on budget cap",
                            ticket.id,
                            exc_info=True,
                        )
                log.warning(
                    "%s: ci-fix agent hit the tool-call budget cap — "
                    "checkpointed, resumable: %s",
                    ticket.id,
                    e,
                )
                return None
            # Record the crash type + message so the history entry written by
            # ``_write_ci_fix_artifact`` can surface *why* the prior attempt
            # died — the next ci_fix run needs that signal.
            self._last_agent_crash_detail = f"{type(e).__name__}: {e}"
            log.exception("%s: ci-fix agent crashed: %s", ticket.id, e)
            return None
        return result

    def _make_ci_log_fetch_fn(
        self, ctx: StageContext, branch: str
    ) -> Callable[[int, bool], str]:
        """Build the host-side forge probe the agent's ``fetch_ci_logs`` tool calls.

        Returns a closure that calls ``forge.fetch_workflow_job_logs()`` for
        a given run id and *full_log* flag, returning the log text.  Transient
        forge errors raise through to the tool's error handler.
        """
        s = ctx.settings

        def fetch_fn(run_id: int, full_log: bool) -> str:
            """Return the workflow-job logs for *run_id* via the forge."""
            forge = get_forge(s, repo_config=ctx.repo_config)
            return forge.fetch_workflow_job_logs(run_id=run_id, full_log=full_log)

        return fetch_fn

    def _reject_in_scope_alerts(
        self,
        ticket: Ticket,
        ctx: StageContext,
        in_scope_alerts: list[dict[str, Any]],
    ) -> Outcome | None:
        """Reject the out-of-scope classification when in-scope alerts exist.

        If any open code-scanning alert lives in this PR's own diff, the
        OUT_OF_SCOPE verdict is wrong for at least those — suppress the spawn
        and return IMPLEMENT_COMPLETE so the ci-fix agent re-runs against the
        in-scope-labelled failing summary.

        Returns:
            ``Outcome(State.IMPLEMENT_COMPLETE)`` when in-scope alerts are
            detected, or ``None`` when there are none (caller should proceed).
        """
        if in_scope_alerts:
            # OUT_OF_SCOPE is wrong for these alerts — suppress the spawn and
            # re-poll so the ci-fix agent re-runs against the in-scope-labelled
            # failing_summary. The identical-failure guard bounds repeated
            # attempts, so the loop stays safe.
            try:
                ctx.service.add_history_note(
                    ticket.id,
                    "ci-fix suppressed out-of-scope spawn: the following CodeQL "
                    "alert(s) are located in THIS PR's own changed files and "
                    "must be fixed in-scope: " + _format_alert_refs(in_scope_alerts),
                )
            except Exception:
                log.warning("%s: failed to record in-scope-alert note", ticket.id)
            return Outcome(State.IMPLEMENT_COMPLETE)
        return None

    def _reject_self_introduced_gate(
        self,
        ticket: Ticket,
        ctx: StageContext,
        commands: list[str],
    ) -> Outcome:
        """Override OUT_OF_SCOPE when this ticket's diff added the failing gate.

        The failing step's ``run:`` command appears in the lines this branch
        adds to ``.github/workflows/**`` — the ticket introduced the gate, so
        the pre-existing debt it reports must be fixed on this branch. Never
        spawn a ``ci_fix_dependency`` ticket; re-poll so the ci-fix agent
        re-runs with the in-scope hint (the identical-failure guard and the
        total-attempt cap bound the loop).
        """
        try:
            ctx.service.add_history_note(
                ticket.id,
                "ci-fix overrode OUT_OF_SCOPE → IN_SCOPE: the failing step(s) "
                "were added by this ticket's own workflow diff, so the debt "
                "they report is fixed on this branch (no dependency ticket): "
                + ", ".join(f"`{c}`" for c in commands),
            )
        except Exception:
            log.warning("%s: failed to record self-introduced-gate note", ticket.id)
        return Outcome(State.IMPLEMENT_COMPLETE)

    def _refresh_stale_branch_once(
        self,
        ticket: Ticket,
        ctx: StageContext,
        branch: str,
    ) -> Outcome | None:
        """Refresh the branch once if it has fallen behind its base.

        When this branch is behind its base, the failure may already be fixed
        on main (a fast-moving main races the ci-fix agent).  Refresh the
        branch once via the forge's server-side update-branch and re-poll CI
        instead of spawning a dependency fix.

        Uses the forge's server-side "behind" signal (NOT the local-clone
        ``branch_is_behind_main``, which never advances after a server-side
        refresh and would loop forever).

        Returns:
            ``Outcome(State.IMPLEMENT_COMPLETE)`` when the branch was refreshed,
            or ``None`` when no refresh is needed (caller should proceed).
        """
        s = ctx.settings
        artifacts_dir = ctx.service.workspace(ticket).artifacts_dir
        refresh_path = artifacts_dir / _CI_REFRESH_COUNTER

        # Stale-branch backstop: when this branch is behind its base, the
        # failure may already be fixed on main (a fast-moving main races the
        # ci-fix agent). Refresh the branch once via the forge's server-side
        # update-branch and re-poll CI instead of spawning a dependency fix.
        # Use the forge's server-side "behind" signal (NOT the local-clone
        # branch_is_behind_main, which never advances after a server-side
        # refresh and would loop forever).
        if _read_counter(refresh_path) == 0:
            try:
                pr = get_forge(s, repo_config=ctx.repo_config).pr_status(
                    source_branch=branch
                )
            except Exception:
                pr = None
            if (pr or {}).get("mergeable_state") == "behind":
                res = get_forge(s, repo_config=ctx.repo_config).update_branch(
                    source_branch=branch
                )
                if res.get("updated") or res.get("reason") == "already up to date":
                    _write_counter(refresh_path, 1)
                    try:
                        ctx.service.add_history_note(
                            ticket.id,
                            "branch was stale — refreshed via forge "
                            "update-branch before classifying out-of-scope; "
                            "re-running CI",
                        )
                    except Exception:
                        log.warning(
                            "%s: failed to record branch-refresh note", ticket.id
                        )
                    return Outcome(State.IMPLEMENT_COMPLETE)
                # update_branch failed (PR not found / HTTP error) — fall
                # through to the normal spawn path so we don't get stuck.
        return None

    def _reroute_when_pr_conflicting(
        self, ticket: Ticket, ctx: StageContext, branch: str
    ) -> Outcome | None:
        """Route a conflicting PR to REBASING instead of spawning the agent.

        The forge reports ``mergeable is False`` only once it has actually
        tried to build the merge commit, so this is a definite answer, not
        the ``None`` "not computed yet" state — which is left alone.

        Returns ``Outcome(State.REBASING)`` when the PR conflicts, else
        ``None`` (caller proceeds to the agent).
        """
        try:
            pr = get_forge(ctx.settings, repo_config=ctx.repo_config).pr_status(
                source_branch=branch
            )
        except Exception as e:
            # Never let a status blip divert the stage — fall through and
            # let the agent run as before.
            log.warning("%s: mergeability probe failed: %s", ticket.id, e)
            return None

        if (pr or {}).get("mergeable") is not False:
            return None

        log.info(
            "%s: PR conflicts with its target — no CI can run; "
            "routing FIXING_CI to REBASING",
            ticket.id,
        )
        return Outcome(
            State.REBASING,
            "PR conflicts with its target branch, so the forge runs no "
            "checks on it — rebasing before any CI fix is attempted.",
        )

    def _suppress_repeat_oos(
        self,
        ticket: Ticket,
        ctx: StageContext,
        failing: list[dict[str, Any]],
        failing_summary: str,
        repo_dir: str,
        branch: str,
        head_sha: str = "",
    ) -> Outcome | None:
        """Re-route a previously-diagnosed OUT_OF_SCOPE failure without a
        fresh LLM turn.

        When the SAME failure (same check-name + annotation signature) was
        already diagnosed OUT_OF_SCOPE on this ticket in a prior cycle, the
        memoized verdict is reconstructed and passed to
        :meth:`_handle_out_of_scope` — which re-consults origin/main (closing
        when green) or re-parks on the reused fix ticket (still red), all
        deterministically, without re-invoking the LLM agent.

        Returns an ``Outcome`` (the re-routed OOS handling) when the failure
        is a known repeat, or ``None`` to proceed to the agent phase — when
        there is no positive evidence to act on (no failing check / no repo
        dir), or the failure has not been diagnosed before (memo miss), so a
        genuinely new in-diff failure always reaches the agent.
        """
        if not failing or not repo_dir:
            return None
        prev = _load_oos_seen(ctx, ticket).get(_oos_seen_key(failing, failing_summary))
        if prev is None:
            # First diagnosis for this exact failure — proceed to the agent.
            return None
        result = CiFixResult(
            status="OUT_OF_SCOPE",
            summary=prev["summary"],
            out_of_scope_reason=prev["out_of_scope_reason"],
            failing_check=prev["failing_check"],
            required_change_area=prev["required_change_area"],
        )
        log.info(
            "%s: repeat OUT_OF_SCOPE failure already diagnosed — re-routing "
            "into deterministic OOS handling without re-running the agent",
            ticket.id,
        )
        return self._handle_out_of_scope(
            ticket,
            ctx,
            branch,
            result,
            failing_summary,
            head_sha,
            repo_dir,
            failing,
        )

    def _retry_transient_ci_failure(
        self,
        ticket: Ticket,
        ctx: StageContext,
        branch: str,
        failing_summary: str,
        head_sha: str,
    ) -> Outcome | None:
        """Retry CI when the failure is classified as a transient flake.

        Before spawning a blocking fix ticket, classify the failure as
        transient (infrastructure flake) vs deterministic (lint/test/type
        error).  Transient failures get automatic CI re-runs (up to
        ``ci_transient_max_retries``) instead of spawning a fix ticket.

        Returns:
            ``Outcome(State.IMPLEMENT_COMPLETE)`` when a transient re-run was
            triggered, or ``None`` when the failure is not transient, retries
            are disabled, or retries are exhausted (caller should proceed to
            spawn a fix ticket).
        """
        from .ci_transient import is_transient_ci_failure

        _CI_TRANSIENT_RETRY_COUNTER = "ci_transient_retry.txt"

        s = ctx.settings
        artifacts_dir = ctx.service.workspace(ticket).artifacts_dir

        if is_transient_ci_failure(failing_summary):
            transient_counter = _read_counter(
                artifacts_dir / _CI_TRANSIENT_RETRY_COUNTER
            )
            if transient_counter < s.ci_transient_max_retries:
                rerun_count = 0
                try:
                    forge = get_forge(s, repo_config=ctx.repo_config)
                    if head_sha:
                        runs = forge.list_workflow_runs(head_sha=head_sha)
                    else:
                        runs = []
                    for run in runs:
                        if run.get("conclusion") == "failure":
                            result_rerun = forge.rerun_workflow(run_id=run["id"])
                            if result_rerun.get("rerun"):
                                rerun_count += 1
                except Exception as exc:
                    log.warning("%s: rerun_workflow failed: %s", ticket.id, exc)

                _write_counter(
                    artifacts_dir / _CI_TRANSIENT_RETRY_COUNTER,
                    transient_counter + 1,
                )

                try:
                    ctx.service.add_history_note(
                        ticket.id,
                        f"transient CI failure detected — auto re-run "
                        f"attempt {transient_counter + 1}/"
                        f"{s.ci_transient_max_retries} "
                        f"({rerun_count} workflow(s) re-queued)",
                    )
                except Exception:
                    log.warning(
                        "%s: failed to record transient-retry note",
                        ticket.id,
                    )

                return Outcome(State.IMPLEMENT_COMPLETE)

            # Retries exhausted — fall through to spawn a fix ticket.
            try:
                ctx.service.add_history_note(
                    ticket.id,
                    f"transient CI failure persists after "
                    f"{s.ci_transient_max_retries} re-run attempts — "
                    f"escalating to fix ticket",
                )
            except Exception:
                log.warning(
                    "%s: failed to record transient-exhausted note",
                    ticket.id,
                )

        return None

    def _spawn_or_reuse_fix(
        self,
        ticket: Ticket,
        ctx: StageContext,
        branch: str,
        result: CiFixResult,
        failing_summary: str,
        head_sha: str,
        out_of_scope_alerts: list[dict[str, Any]],
        repo_dir: str = "",
        failing: list[dict[str, Any]] | None = None,
    ) -> Outcome:
        """Spawn or reuse a dependency-fix ticket for the out-of-scope failure.

        Builds a deterministic title/description so the spawn is idempotent
        across cycles, delegates to
        :func:`~.dependency_fix.spawn_dependency_fix`, clears the
        ``depends_on`` relationship on the original ticket, and resets the
        per-ticket refresh counter.

        Returns:
            An ``Outcome`` from the spawn call (always returns a value —
            unlike the other helpers that return ``None`` to signal "proceed").
        """
        artifacts_dir = ctx.service.workspace(ticket).artifacts_dir
        refresh_path = artifacts_dir / _CI_REFRESH_COUNTER

        # --- Record this OUT_OF_SCOPE diagnosis for the next cycle ---
        # Persist the verdict keyed on the failure's identity (check-name +
        # annotation signature) so a later cycle of the SAME ticket can
        # short-circuit straight into this deterministic OOS routing without
        # re-invoking the LLM agent (within-ticket cross-cycle memory).  Runs
        # regardless of whether the pass below parks, reuses, or closes, so
        # the diagnosis is always available to the next cycle.
        memo = _load_oos_seen(ctx, ticket)
        memo[_oos_seen_key(failing or [], failing_summary)] = {
            "summary": result.summary,
            "out_of_scope_reason": result.out_of_scope_reason,
            "failing_check": result.failing_check,
            "required_change_area": result.required_change_area,
        }
        _save_oos_seen(ctx, ticket, memo)

        # Deterministic title so the spawn is idempotent across cycles AND
        # across parent tickets. It must NOT embed LLM output
        # (result.failing_check / required_change_area vary in wording
        # between agent runs, so the title dedup never matched — 6 duplicate
        # dependency tickets for one repo-level parse failure, 2026-09-01).
        check_names = _extract_check_names(failing_summary)
        title = f"ci_fix: out-of-scope CI failure — {check_names}"
        description = (
            f"## Out-of-scope CI failure routed from {ticket.id}\n\n"
            f"**Failing check:** {result.failing_check}\n\n"
            f"**Required change area:** {result.required_change_area}\n\n"
            f"**Why out of scope:** {result.out_of_scope_reason}\n"
        )
        # The OUT_OF_SCOPE verdict spawns THIS ticket as the fix — there is
        # no sibling ci_fix_dependency ticket behind it.  The ci-fix prompt's
        # triage template tells the SOURCE ticket to "report OUT_OF_SCOPE
        # (routed to a ci_fix_dependency ticket) and do not fix it in this
        # one"; when the LLM echoes that phrasing into required_change_area,
        # the spawned spec self-delegates and its implement pass closes with
        # an empty diff while the advisory stays red on main
        # (ci-fix-noop-close-without-verifying-advisory-resolved, robotsix-http
        # 20261118T180519Z-…-2dfb).  State ownership explicitly so the
        # spawned ticket instructs implement to perform the change itself.
        description += (
            "\n**This ticket IS the dependency fix.** The OUT_OF_SCOPE verdict "
            "that routed this failure here raised this ticket as the fix — "
            "there is no separate sibling fix ticket, so the required change "
            "area above must be performed BY THIS TICKET's implement pass "
            "(e.g. run the named `uv lock --upgrade-package <pkg>` command and "
            "commit the updated `uv.lock`). Do not treat it as handled "
            "elsewhere.\n"
        )
        if out_of_scope_alerts:
            # Name the specific out-of-scope rule ids + paths so the dependency
            # fixer knows exactly which alerts to address (AC3).
            description += (
                "\n**Out-of-scope code-scanning alert(s):** "
                f"{_format_alert_refs(out_of_scope_alerts)}\n"
            )
        # A lychee link-checker network error / timeout that survived the
        # transient re-runs is almost always a flaky external host, not a
        # broken link.  Propose adding the URL(s) to the lychee exclude list
        # rather than leaving the fixer to guess at a "CI pipeline" change.
        from .ci_transient import (
            extract_lychee_failing_urls,
            is_transient_lychee_network_failure,
        )

        if is_transient_lychee_network_failure(failing_summary):
            lychee_urls = extract_lychee_failing_urls(failing_summary)
            url_list = (
                "".join(f"\n- `{url}`" for url in lychee_urls)
                if lychee_urls
                else "\n- (see the failing lychee output above)"
            )
            description += (
                "\n**Suggested fix:** the lychee link check failed with a "
                "network error / timeout that persisted across automatic "
                "re-runs — a flaky external host, not a broken link. Add the "
                "URL(s) below to the linkcheck job's `--exclude` list in "
                "`.github/workflows/ci.yml`, or the `exclude`/`--exclude` "
                "entries in `lychee.toml` / the `.pre-commit-config.yaml` "
                "lychee hook args, rather than making a CI-pipeline "
                f"change:{url_list}\n"
            )
        # Implement/review on the spawned ticket cannot read the CI log —
        # carry the run URL, installed packages and failing-step tail so
        # they never guess (or ask_user) about the CI environment.
        evidence = build_failing_run_evidence(failing_summary)
        if evidence:
            description += f"\n{evidence}"
        # Deterministic concrete-remediation block: the implement stage on
        # the spawned ticket is network-isolated and cannot re-fetch the
        # failing run log, so the spec must carry what THIS pass already
        # extracted from it — the failing run id (for fetch_ci_logs), the
        # advisory/CVE ids the log names, and the concrete target — never
        # "depends on which CVE Trivy reports"
        # (ci-fix-out-of-scope-spec-embeds-concrete-remediation).
        remediation = build_concrete_remediation(failing_summary)
        if remediation:
            description += f"\n{remediation}"
        # Record the toolchain versions the workflow pins (flutter-version,
        # python-version, …) so the fixer uses the same formatter/linter
        # version as CI instead of whatever the sandbox has.
        if repo_dir:
            pins = workflow_toolchain_pins(
                repo_dir, failing_run_commands(failing_summary)
            )
            if pins:
                description += (
                    "\n**CI toolchain pins (use the same versions as CI):**\n"
                    + "".join(f"- `{p}`\n" for p in pins)
                )
        block_reason = "CI failure is out of scope for this ticket"

        # Dedup fingerprint from the failing CHECK NAMES only — an
        # out-of-scope failure is a repo-level condition. The raw summary
        # embeds per-branch detail (the run's html_url) and the
        # consecutive-identical backstop's fingerprint additionally embeds
        # head_sha, so every parent ticket parked on its own branch hashed
        # differently and the label dedup never matched across parents:
        # each spawned its own duplicate fix ticket for the same repo-wide
        # failure (6 duplicates in 35 minutes, 2026-09-01).
        board_id = ctx.repo_config.board_id if ctx.repo_config else ""
        fingerprint = _ci_failure_fingerprint(check_names, board_id)
        dedup_labels = [f"ci_fp:{fingerprint}"]

        # Recurrence detection: the same root failure (e.g. an npm ERESOLVE
        # a Dependabot bump keeps reintroducing) can surface under different
        # check names, so it is keyed on a log-derived signature instead.
        # A match against a closed fix ticket demands a recurrence guard.
        signature = ci_fix_recurrence.extract_failure_signature(failing_summary)
        if signature:
            sig_label = ci_fix_recurrence.signature_label(signature)
            dedup_labels.append(sig_label)
            if board_id:
                try:
                    prior = ci_fix_recurrence.find_prior_fixes(ctx, sig_label, board_id)
                except Exception:
                    log.warning(
                        "%s: recurrence lookup failed", ticket.id, exc_info=True
                    )
                    prior = []
                if prior:
                    description += ci_fix_recurrence.format_recurrence_section(
                        signature, prior
                    )
        # Same-CVE dedup: the ci_fp label is keyed on check names, so two
        # runs hitting the same advisory under different check-name
        # spellings never collide on it and each spawns its own fix that
        # rewrites the same .trivyignore entry (three PRs churning the one
        # CVE-2026-97054 ignore within 3h, 2026-11-19).  Key an extra label
        # on the concrete advisory/CVE ids parsed from the failing log —
        # that id IS the ignore-key/remediation target, identical whichever
        # check surfaced it — so resolve_existing_fix below reuses the open
        # fix ticket instead of spawning a sibling.
        advisory_ids = extract_advisory_ids(failing_summary)
        if advisory_ids:
            dedup_labels.append(advisory_dedup_label(advisory_ids))
        # Re-drive instead of duplicate: when a fix ticket for the same
        # failing check already exists (even one parked BLOCKED by an
        # earlier vague spec), update ITS spec with the concrete remediation
        # this pass extracted and re-enqueue it — never spawn a fresh ticket
        # that parks on the stuck anchor
        # (ci-fix-out-of-scope-spec-embeds-concrete-remediation).
        existing_fix_id = dependency_fix.resolve_existing_fix(
            ctx,
            dedup_labels=dedup_labels,
            title=title,
            source_kind=SourceKind.CI_FIX_DEPENDENCY,
            board_id=board_id or None,
            exclude_id=ticket.id,
        )
        if existing_fix_id:
            _enrich_reused_fix_spec(ctx, existing_fix_id, remediation, ticket)

        # When the failing check is already GREEN at origin/main HEAD, the
        # fix has landed on main — parking behind a fix ticket (or re-driving
        # a stale BLOCKED one stuck on an "unverified already fixed" loop)
        # would leave the parked chain blocked forever.  Close this ticket as
        # no-change-needed and, when an existing fix ticket is being reused,
        # close it too so every parked ticket auto-resumes and ci-auto-close
        # finishes the chain
        # (ci-fix-out-of-scope-parks-behind-stale-blocked-fix).
        green_outcome = self._close_when_fix_already_on_main(
            ticket, ctx, existing_fix_id, failing, repo_dir
        )
        if green_outcome is not None:
            return green_outcome

        # A ci_fix dependency ticket IS the fix for one shared-check debt.
        # When ITS OWN fixing_ci pass returns OUT_OF_SCOPE, the failing check
        # is a SIBLING pre-existing shared-check debt, not this ticket's. It
        # must not re-park behind that sibling's fix ticket (the previous
        # behaviour) — parking a fix ticket behind another fix ticket builds
        # a fix->fix->fix chain that deadlocks when the debt classes stay
        # mutually red (each fix ticket parks behind the other's, none ever
        # reaches DONE, and the ordinary source chain that spawned them stays
        # blocked forever). Instead: route the sibling debt to its canonical
        # owning fix ticket and mark THIS ticket DONE so its parked
        # ordinary-source chain auto-resumes — that chain owns the sibling
        # debt's parking.
        if ticket.source == SourceKind.CI_FIX_DEPENDENCY:
            return self._fix_ticket_oos_done(
                ticket,
                ctx,
                existing_fix_id,
                title=title,
                description=description,
                dedup_labels=dedup_labels,
                block_reason=block_reason,
            )

        outcome = dependency_fix.spawn_dependency_fix(
            ticket,
            ctx,
            title=title,
            description=description,
            source_kind=SourceKind.CI_FIX_DEPENDENCY,
            block_reason_prefix=block_reason,
            priority=ticket.priority,
            dedup_labels=dedup_labels,
        )

        # Clear the depends-on relationship that spawn_dependency_fix set
        # on the original ticket.  The unblocks relationship on the fix
        # ticket is sufficient — when the fix completes it auto-unblocks
        # this ticket.  Leaving depends_on set would block the operator's
        # resume-blocked: the dependency check in _process_ticket_inner
        # short-circuits before the ci_fix stage ever runs, parking the
        # ticket in FIXING_CI indefinitely.
        ctx.service.set_depends_on(ticket.id, [])

        # Reset the per-ticket refresh counter so a later re-entry (after
        # auto-unblock + a fresh pipeline pass) starts clean.
        _write_counter(refresh_path, 0)

        return outcome

    def _fix_ticket_oos_done(
        self,
        ticket: Ticket,
        ctx: StageContext,
        existing_fix_id: str | None,
        *,
        title: str,
        description: str,
        dedup_labels: list[str] | None,
        block_reason: str,
    ) -> Outcome:
        """Close a ``ci_fix`` dependency-fix ticket as DONE instead of
        re-parking it behind a sibling fix for pre-existing shared-check debt.

        A CI_FIX_DEPENDENCY ticket exists to repair exactly one shared-check
        debt. An OUT_OF_SCOPE verdict on its own fixing_ci pass means the
        failing check is a SIBLING pre-existing debt, not this ticket's own.
        Parking it behind that sibling's fix ticket would build a fix->fix
        chain that deadlocks when the debt classes stay mutually red — each
        fix ticket parks behind the other's and none ever reaches DONE, so
        the ordinary source chain that spawned them stays blocked forever.

        Instead: ensure the sibling debt has a single canonical owning fix
        ticket (dedup, create it once), record the handoff, and mark THIS
        ticket DONE — its own remediation is complete — so its parked
        ordinary-source chain auto-resumes. That chain owns the sibling
        debt's parking (it re-parks on the canonical fix when it resumes).
        """
        sibling_fix_id = existing_fix_id
        if sibling_fix_id is None:
            sibling_fix_id = dependency_fix.ensure_canonical_fix(
                ctx,
                title=title,
                description=description,
                source_kind=SourceKind.CI_FIX_DEPENDENCY,
                priority=ticket.priority,
                dedup_labels=dedup_labels,
                exclude_id=ticket.id,
            )
        try:
            ctx.service.add_history_note(
                ticket.id,
                "out-of-scope sibling check is pre-existing shared-check debt "
                f"owned by fix ticket {sibling_fix_id}; this fix ticket does "
                "not re-park behind it (no fix→fix chain). Marking DONE — its "
                "own remediation is complete.",
            )
        except Exception:
            log.warning("%s: failed to record sibling-debt handoff note", ticket.id)
        # Clear any parking edge this fix ticket acquired from an earlier
        # re-park so it is not left BLOCKED behind a sibling when it reaches
        # DONE (its own unblocks edges still fire to resume the ordinary chain).
        ctx.service.set_depends_on(ticket.id, [])
        return Outcome(
            State.DONE,
            f"{block_reason}. This ticket is itself the dependency fix for its "
            "own check and does not re-park behind a sibling fix ticket for "
            "the out-of-scope shared-check debt; the ordinary source chain "
            "that spawned it owns that debt's parking (routed to canonical "
            f"fix {sibling_fix_id}). Marked DONE — its own remediation is "
            "complete.",
        )

    def _close_when_fix_already_on_main(
        self,
        ticket: Ticket,
        ctx: StageContext,
        existing_fix_id: str | None,
        failing: list[dict[str, Any]] | None,
        repo_dir: str,
    ) -> Outcome | None:
        """Return a DONE no-change outcome when the check is green at main.

        The OUT_OF_SCOPE verdict this pass is about to park on may be stale:
        the fix a parked chain is waiting on could have already merged on
        main while the fix ticket itself stayed BLOCKED on an "unverified
        already fixed" loop.  Consult the failing check's CURRENT status at
        ``origin/main`` HEAD (host-side forge) and, when it is green, close
        this ticket as no-change-needed and close the reused fix ticket (if
        any) so its parked chain auto-resumes instead of waiting forever.

        Returns ``None`` (proceed to park) when there is no positive green
        signal — the failing-check list is absent, the target head is
        red/pending/unresolvable, or the consultation fails — so a ticket is
        only closed as no-change on solid evidence.
        """
        if not failing or not repo_dir:
            return None
        try:
            target = target_branch_for(ctx.settings, ctx.repo_config)
            green, evidence = target_head_green(
                ctx.settings,
                ctx.repo_config,
                repo_dir,
                failing,
                target=target,
            )
        except Exception:
            log.exception(
                "%s: origin/main green-check consultation failed — proceeding to park",
                ticket.id,
            )
            return None
        if not green:
            return None

        if existing_fix_id:
            try:
                # mark_done (not transition) is the escape hatch that allows a
                # BLOCKED ticket to be force-closed and fires its unblocks
                # edges, so the parked chain auto-resumes.
                ctx.service.mark_done(
                    existing_fix_id,
                    note=(
                        "no change needed — the failing check is already green "
                        f"at origin/main HEAD ({evidence}); fix resolved on "
                        "main. Closing to unblock the parked chain."
                    ),
                )
            except Exception:
                log.warning(
                    "%s: failed to close stale fix ticket %s",
                    ticket.id,
                    existing_fix_id,
                    exc_info=True,
                )
        ctx.service.set_depends_on(ticket.id, [])
        return Outcome(
            State.DONE,
            "no change needed — the failing check is already green at "
            f"origin/main HEAD ({evidence}); the fix is on main. Routing the "
            "parked chain to ci-auto-close instead of parking behind a stale "
            "fix ticket.",
        )

    def _handle_out_of_scope(
        self,
        ticket: Ticket,
        ctx: StageContext,
        branch: str,
        result: CiFixResult,
        failing_summary: str,
        head_sha: str = "",
        repo_dir: str = "",
        failing: list[dict[str, Any]] | None = None,
    ) -> Outcome:
        """Route an out-of-scope CI failure to a dedicated fix ticket.

        Before spawning, detect a *stale* branch (one behind its base, where
        the failure may already be fixed on main) and refresh it once via the
        forge's server-side update-branch primitive instead of spawning a
        dependency fix. Otherwise delegates the spawn-or-reuse + wire + park
        logic to :func:`~.dependency_fix.spawn_dependency_fix`, which is shared
        with the implement-stage baseline check (and, later, verify /
        review / merge).

        When the verdict attributes the failure to the CI *environment* (e.g.
        a hosted-runner JDK upgrade incompatible with the pinned Gradle
        wrapper), the OUT_OF_SCOPE verdict is only accepted after the latest
        target-branch CI run for the failing check is consulted
        (:meth:`_verify_env_drift_on_target`) — never on the agent's
        inference alone, since the sandbox's ``gh`` is unauthenticated.
        """
        # Deterministic in-diff guard: the LLM's OUT_OF_SCOPE verdict must not
        # be the only safety net. If ANY open code-scanning alert lives in this
        # PR's own diff, the verdict is wrong for at least those — do NOT spawn
        # a dependency fixer; route back to re-run the agent against the
        # in-scope-labelled summary instead.
        in_scope_alerts, out_of_scope_alerts = _partition_open_alerts(ctx, branch)

        alert_outcome = self._reject_in_scope_alerts(ticket, ctx, in_scope_alerts)
        if alert_outcome is not None:
            return alert_outcome

        refresh_outcome = self._refresh_stale_branch_once(ticket, ctx, branch)
        if refresh_outcome is not None:
            return refresh_outcome

        transient_outcome = self._retry_transient_ci_failure(
            ticket, ctx, branch, failing_summary, head_sha
        )
        if transient_outcome is not None:
            return transient_outcome

        merged_outcome = self._recheck_after_merged_fix(
            ticket, ctx, branch, failing_summary, head_sha, repo_dir
        )
        if merged_outcome is not None:
            return merged_outcome

        # Environment-drift confirmation gate: an OUT_OF_SCOPE verdict
        # attributed to the CI environment (runner/toolchain drift) is only
        # recorded after the latest target-branch CI run for the failing
        # check confirms the same failure — otherwise the verdict rests on
        # the agent's inference alone (the sandbox's gh is unauthenticated)
        # and is treated as ticket-introduced instead.
        env_outcome = self._verify_env_drift_on_target(
            ticket, ctx, result, failing_summary, repo_dir, failing
        )
        if env_outcome is not None:
            return env_outcome

        return self._spawn_or_reuse_fix(
            ticket,
            ctx,
            branch,
            result,
            failing_summary,
            head_sha,
            out_of_scope_alerts,
            repo_dir,
            failing,
        )

    def _verify_env_drift_on_target(
        self,
        ticket: Ticket,
        ctx: StageContext,
        result: CiFixResult,
        failing_summary: str,
        repo_dir: str,
        failing: list[dict[str, Any]] | None = None,
    ) -> Outcome | None:
        """Accept an environment-drift OUT_OF_SCOPE verdict only on evidence.

        When ``result.out_of_scope_reason`` attributes the failure to the CI
        environment (runner image / pre-installed toolchain drift), consult
        the target branch's latest CI run for the failing check via the
        host-side forge and:

        * **confirmed** (the same check fails on the target branch): record a
          history note with the evidence and return ``None`` so the caller
          proceeds to park on the shared dependency-fix ticket.
        * **not confirmed** (target green/pending, no CI status, unresolvable
          head, or a consultation error): do NOT record the OUT_OF_SCOPE
          verdict — the failure may be ticket-introduced.  Return
          ``Outcome(State.IMPLEMENT_COMPLETE)`` so the stage re-polls and the
          agent re-runs in-scope (the identical-failure guard and the
          total-attempt cap bound the loop).

        Returns ``None`` (proceed to spawn) when the verdict is NOT
        environment-drift attributed, so today's path for out-of-diff code
        debt (e.g. CodeQL alerts) is untouched.
        """
        if not is_environment_drift_attribution(result.out_of_scope_reason):
            return None

        try:
            target = target_branch_for(ctx.settings, ctx.repo_config)
            confirmed, evidence = confirm_failure_on_target(
                ctx.settings,
                ctx.repo_config,
                repo_dir,
                failing or [],
                target=target,
            )
        except Exception:
            log.exception(
                "%s: environment-drift OUT_OF_SCOPE consultation failed — "
                "suppressing the unverified verdict",
                ticket.id,
            )
            confirmed, evidence = False, "consultation raised unexpectedly"

        if confirmed:
            note = (
                "ci-fix confirmed OUT_OF_SCOPE for an environment-wide CI "
                f"failure: the failing check also fails on `{target}` "
                f"({evidence}). Parking on the shared dependency-fix ticket."
            )
            try:
                ctx.service.add_history_note(ticket.id, note)
            except Exception:
                log.warning(
                    "%s: failed to record env-drift confirmation note", ticket.id
                )
            return None

        note = (
            "ci-fix overrode OUT_OF_SCOPE → IN_SCOPE: the failure was "
            f"attributed to environment drift but is NOT confirmed on "
            f"`{target}` ({evidence}). An OUT_OF_SCOPE verdict is only "
            "recorded after the latest target CI run for the check is "
            "consulted (the sandbox's gh cannot verify main) — the failure "
            "is treated as likely ticket-introduced and re-polled for an "
            "in-scope fix (the identical-failure guard + attempt cap bound "
            "the loop)."
        )
        try:
            ctx.service.add_history_note(ticket.id, note)
        except Exception:
            log.warning(
                "%s: failed to record env-drift suppress note",
                ticket.id,
            )
        return Outcome(State.IMPLEMENT_COMPLETE, note)

    def _recheck_after_merged_fix(
        self,
        ticket: Ticket,
        ctx: StageContext,
        branch: str,
        failing_summary: str,
        head_sha: str,
        repo_dir: str = "",
    ) -> Outcome | None:
        """Re-run CI instead of re-spawning when the fix already merged.

        When the most recent dependency ticket carrying this failure's
        ``ci_fp:`` fingerprint (or, for advisory-keyed runs, the matching
        ``ci_cve:`` same-advisory label) has merged, check whether its
        merge commit
        is an ancestor of *head_sha*: if NOT, the failure is stale by
        construction (whatever the run timestamps) and the branch is
        refreshed; if it IS, the failure genuinely recurred and the caller
        spawns. Only when the merge commit cannot be resolved does the
        older heuristic apply: the fix merged AFTER every failing run on
        *head_sha* started → refresh the branch if it is behind, else
        re-run the failed workflows. One-shot per merged fix ticket
        (recorded in an artifact), so a failure that genuinely persists
        after the re-check still spawns a new ticket.

        Returns ``Outcome(State.IMPLEMENT_COMPLETE)`` when a re-check was
        triggered, else ``None`` (caller proceeds to spawn).
        """
        if not head_sha:
            return None
        board_id = ctx.repo_config.board_id if ctx.repo_config else ""
        fingerprint = _ci_failure_fingerprint(
            _extract_check_names(failing_summary), board_id
        )
        # Match merged fixes on the CVE-keyed label too: a same-advisory fix
        # that merged under different check-name spellings must still stop a
        # fresh spawn (three PRs rewriting one CVE-2026-97054 .trivyignore
        # entry, 2026-11-19).
        merged_labels = [f"ci_fp:{fingerprint}"]
        advisory_ids = extract_advisory_ids(failing_summary)
        if advisory_ids:
            merged_labels.append(advisory_dedup_label(advisory_ids))
        try:
            merged = dependency_fix.find_merged_fix(
                ctx, merged_labels, board_id or ticket.board_id
            )
        except Exception as exc:
            log.warning("%s: merged-fix lookup failed: %s", ticket.id, exc)
            return None
        if merged is None:
            return None
        fix_id, merged_at, merge_sha = merged

        workspace = ctx.service.workspace(ticket)
        marker = workspace.artifacts_dir / _CI_MERGED_RECHECK
        try:
            if marker.read_text().strip() == fix_id:
                return None
        except OSError:
            # No marker yet (first recheck for this fix) — proceed.
            pass

        forge = get_forge(ctx.settings, repo_config=ctx.repo_config)

        in_head = (
            _merge_in_head(
                repo_dir or str(workspace.dir / "repo"),
                merge_sha,
                head_sha,
                target_branch_for(ctx.settings, ctx.repo_config),
            )
            if merge_sha
            else None
        )
        if in_head is True:
            # The fix is in this head and CI still fails: genuine recurrence.
            return None
        if in_head is False:
            try:
                forge.update_branch(source_branch=branch)
            except Exception as exc:
                log.warning("%s: merged-fix branch refresh failed: %s", ticket.id, exc)
                return None
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(fix_id)
            try:
                ctx.service.add_history_note(
                    ticket.id,
                    f"out-of-scope fix {fix_id} merged but not in head; "
                    "refreshed branch instead of re-spawning",
                )
            except Exception:
                log.warning("%s: failed to record merged-fix note", ticket.id)
            return Outcome(State.IMPLEMENT_COMPLETE)

        try:
            runs = [
                r
                for r in forge.list_workflow_runs(head_sha=head_sha)
                if r.get("conclusion") == "failure"
            ]
        except Exception as exc:
            log.warning("%s: list_workflow_runs failed: %s", ticket.id, exc)
            return None
        started = [_parse_ts(r.get("created_at")) for r in runs]
        if not started or any(s is None or s >= merged_at for s in started):
            return None

        action = "re-running CI"
        try:
            pr = forge.pr_status(source_branch=branch)
            if (pr or {}).get("mergeable_state") == "behind":
                forge.update_branch(source_branch=branch)
                action = "refreshed branch"
            else:
                for run in runs:
                    forge.rerun_workflow(run_id=run["id"])
        except Exception as exc:
            log.warning("%s: merged-fix re-check failed: %s", ticket.id, exc)
            return None

        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(fix_id)
        try:
            ctx.service.add_history_note(
                ticket.id,
                f"out-of-scope fix {fix_id} already merged; {action} "
                "instead of re-spawning",
            )
        except Exception:
            log.warning("%s: failed to record merged-fix note", ticket.id)
        return Outcome(State.IMPLEMENT_COMPLETE)

    def _finalize_success(
        self,
        ticket: Ticket,
        ctx: StageContext,
        repo_dir: str,
        branch: str,
    ) -> Outcome:
        """On agent DONE: deterministically verify the agent's push landed
        and clobbered no foreign commits, then return to IMPLEMENT_COMPLETE so
        the merge stage re-verifies CI and promotes to HUMAN_MR_APPROVAL.

        The agent is one-shot (no CI verification), so this is a cheap
        safety net (foreign-push / lost-push detection). A lost push (remote
        HEAD != local HEAD — usually a lease rejection after the mill rebased
        the branch concurrently) is re-landed automatically: fetch + rebase
        the branch onto its current remote tip, re-push with lease, bounded
        by ``_CI_PUSH_RETRY_BUDGET`` attempts, before blocking with a
        transient-lease-rejection note. Only a fix that cannot be re-applied
        (rebase conflict / fetch failure) or a clobbered foreign commit
        blocks immediately. On a clean landing the refresh counter is reset
        so a later, independent staleness can rebase once more.
        """
        s = ctx.settings
        remote_url = _resolve_remote_url(s, ctx.repo_config)
        token = github_push_token(s, repo_config=ctx.repo_config)
        target = target_branch_for(s, ctx.repo_config)
        repo = Path(repo_dir)
        refresh_path = ctx.service.workspace(ticket).artifacts_dir / _CI_REFRESH_COUNTER

        # Deterministic post-check: verify the agent's push actually
        # landed and no foreign commits were clobbered.
        check = git_ops.post_push_check(
            repo,
            branch=branch,
            target=target,
            remote_url=remote_url,
            token=token,
        )

        if check is git_ops.PostPushResult.PASS:
            # Genuine forward progress — allow a future staleness to refresh again.
            _write_counter(refresh_path, 0)
            log.info("%s: ci fix reported DONE, push verified", ticket.id)
            return Outcome(State.IMPLEMENT_COMPLETE)

        if check is git_ops.PostPushResult.NOT_LANDED:
            # The agent reported DONE but its push did not land — almost
            # always a lease rejection because the mill rebased the branch
            # concurrently and the remote tip moved out from under the
            # agent's expected SHA. The fix commits are still safe locally;
            # re-land them deterministically for a bounded number of
            # attempts: fetch + rebase the branch onto its current remote
            # tip, re-push with lease, re-verify. Only block for a human
            # once the budget is exhausted, and only a fix that cannot be
            # re-applied (rebase conflict) or a clobbered foreign commit is
            # 'substantive' enough to block immediately.
            for attempt in range(1, _CI_PUSH_RETRY_BUDGET + 1):
                if not git_ops.try_rebase_onto_branch(
                    repo, branch, remote_url=remote_url, token=token
                ):
                    log.warning(
                        "%s: ci-fix push did not land and the fix could not "
                        "be re-applied onto the current remote branch "
                        "(attempt %d/%d) — blocking",
                        ticket.id,
                        attempt,
                        _CI_PUSH_RETRY_BUDGET,
                    )
                    return Outcome(
                        State.BLOCKED,
                        "ci fix agent reported DONE but the push did not land "
                        "(remote HEAD != local HEAD) and the fix could not be "
                        "re-applied onto the current remote branch (rebase "
                        "conflict or fetch failure) — the fix must be redone "
                        "against the new base. Resume-blocked to retry from "
                        "human_mr_approval.",
                    )
                try:
                    git_ops.push_with_lease(repo, branch, remote_url, token)
                except subprocess.SubprocessError:
                    log.warning(
                        "%s: ci-fix push retry %d/%d rejected (lease/"
                        "transient) — retrying",
                        ticket.id,
                        attempt,
                        _CI_PUSH_RETRY_BUDGET,
                    )
                    continue
                check = git_ops.post_push_check(
                    repo,
                    branch=branch,
                    target=target,
                    remote_url=remote_url,
                    token=token,
                )
                if check is git_ops.PostPushResult.PASS:
                    _write_counter(refresh_path, 0)
                    log.info(
                        "%s: ci fix reported DONE, push re-landed after retry",
                        ticket.id,
                    )
                    return Outcome(State.IMPLEMENT_COMPLETE)
                if check is git_ops.PostPushResult.FOREIGN_DIVERGENCE:
                    log.warning(
                        "%s: ci-fix post-check failed — remote branch carries "
                        "foreign-authored commits; a human may have pushed",
                        ticket.id,
                    )
                    return Outcome(
                        State.BLOCKED,
                        "ci fix agent reported DONE but the remote branch carries "
                        "foreign-authored commits — a human likely pushed to the PR "
                        "branch. Manual reconciliation required. "
                        "Resume-blocked to retry from human_mr_approval.",
                    )
                if check is git_ops.PostPushResult.UNAVAILABLE:
                    log.warning(
                        "%s: ci-fix post-check unavailable (fetch failed) — re-polling",
                        ticket.id,
                    )
                    return Outcome(State.IMPLEMENT_COMPLETE)
                # Still NOT_LANDED — the remote moved again; loop.
            log.warning(
                "%s: ci-fix push did not land after %d auto-retries "
                "(remote HEAD != local HEAD) — blocking for human",
                ticket.id,
                _CI_PUSH_RETRY_BUDGET,
            )
            return Outcome(
                State.BLOCKED,
                "ci fix agent reported DONE but the push did not land "
                "(remote HEAD != local HEAD) after "
                f"{_CI_PUSH_RETRY_BUDGET} auto-retries — push lease rejection "
                "(transient), not a fix failure. Resume-blocked to retry "
                "from human_mr_approval.",
            )

        if check is git_ops.PostPushResult.FOREIGN_DIVERGENCE:
            log.warning(
                "%s: ci-fix post-check failed — remote branch carries "
                "foreign-authored commits; a human may have pushed",
                ticket.id,
            )
            return Outcome(
                State.BLOCKED,
                "ci fix agent reported DONE but the remote branch carries "
                "foreign-authored commits — a human likely pushed to the PR "
                "branch. Manual reconciliation required. "
                "Resume-blocked to retry from human_mr_approval.",
            )

        # UNAVAILABLE — transient fetch failure, re-poll.
        log.warning(
            "%s: ci-fix post-check unavailable (fetch failed) — re-polling",
            ticket.id,
        )
        return Outcome(State.IMPLEMENT_COMPLETE)
