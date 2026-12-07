"""Shared PR preamble and auto-merge eligibility for the merge stage.

:class:`PrBaselineMixin` holds the helpers common to every merge poll
path rather than any single one:

- ``_check_pr_baseline`` — the shared PR-status preamble (merged / closed
  / missing handling) used by the IMPLEMENT_COMPLETE, HUMAN_MR_APPROVAL
  and WAITING_AUTO_MERGE polls.
- ``_closed_pr_branch_is_empty`` — the net-diff check that decides whether
  a closed-unmerged PR is a genuine no-op.
- ``_auto_merge_eligible`` — the config-and-forge gate that every path
  consults before an autonomous merge.

These methods resolve at runtime through the assembled
:class:`~.core.MergeStage` MRO and are declared for the type checker on
:class:`~._base._MergeStageBase`; this module imports no sibling mixin.
"""

from __future__ import annotations

import fnmatch
import re
import time
from pathlib import Path
from typing import Any

from ...config import target_branch_for
from ...core.models import SourceKind, Ticket
from ...core.states import State
from ...scm.forge import Forge, get_forge
from ..base import Outcome, StageContext
from ..refine.helpers import _WORKFLOW_SENSITIVE_GLOB
from ._base import _MergeStageBase
from ._shared import (
    _PR_MISSING_COUNT,
    _next_consecutive,
    _reset_consecutive,
    _verify_merge_ancestor,
    log,
)


def _extract_tracked_pr_url(description: str) -> str | None:
    """Extract the tracked PR URL from a tracker ticket description.

    Looks for the line ``- URL: <url>`` written by ``_file_foreign_ticket`` /
    ``_file_orphan_ticket``.  Returns ``None`` when not found.
    """
    m = re.search(r"- URL: (https://[^\s]+)", description)
    return m.group(1) if m else None


# Bounded-retry budget for the PR file-list fetch.  GitHub API failures
# (rate limit, network, 5xx) are usually transient; a single failed fetch
# must not park a mechanical additive change behind human review.  The
# sensitive-path gate still fails closed once every attempt has failed.
_PR_FILES_FETCH_MAX_ATTEMPTS = 3
_PR_FILES_FETCH_RETRY_DELAY_S = 10.0


def _fetch_pr_files_with_retry(
    forge: Forge, source_branch: str
) -> list[dict[str, Any]] | None:
    """Fetch the PR file list, retrying transient forge failures.

    The forge's own HTTP layer already retries individual requests, but a
    sustained rate-limit / connection outage can still surface here as an
    exception.  Retry with bounded backoff (3 attempts, ~20s of sleeps)
    *before* the content gate runs, so the conservative 'cannot prove
    additive/config-only' verdict is only reached once the retries are
    exhausted.  Returns ``None`` when every attempt failed.
    """
    for attempt in range(1, _PR_FILES_FETCH_MAX_ATTEMPTS + 1):
        try:
            return forge.pr_files(source_branch=source_branch)
        except Exception as e:  # forge failures are broad
            if attempt >= _PR_FILES_FETCH_MAX_ATTEMPTS:
                log.warning(
                    "merge: failed to fetch PR file list after %d attempts: %s",
                    attempt,
                    e,
                )
                return None
            log.info(
                "merge: PR file list fetch attempt %d/%d failed (%s); retrying",
                attempt,
                _PR_FILES_FETCH_MAX_ATTEMPTS,
                e,
            )
            time.sleep(_PR_FILES_FETCH_RETRY_DELAY_S)
    return None


class PrBaselineMixin(_MergeStageBase):
    """Shared PR preamble and auto-merge eligibility gate for the merge stage."""

    def _check_pr_baseline(
        self,
        ticket: Ticket,
        ctx: StageContext,
        branch: str,
        same_state: State,
        *,
        verify_merge: bool = False,
    ) -> tuple[dict[str, Any] | None, Outcome | None]:
        """Shared PR preamble: fetch status & handle merged/closed/None/error.

        Returns ``(pr, None)`` when the PR is open and not merged/closed.
        Returns ``(None, outcome)`` for early-return cases:
        - error fetching PR → *same_state*
        - no PR found → *same_state*
        - PR merged → ``State.DONE``
        - PR closed → ``State.BLOCKED``

        When *verify_merge* is True and the PR is reported merged, the
        helper confirms the merge is actually present on the target branch
        (``_verify_merge_ancestor``).  If the verification fails the
        outcome is ``State.IMPLEMENT_COMPLETE`` instead of DONE.
        """
        s = ctx.settings
        try:
            pr = get_forge(s, repo_config=ctx.repo_config).pr_status(
                source_branch=branch
            )
        except Exception as e:
            log.warning("%s: PR status check failed (retry): %s", ticket.id, e)
            return None, Outcome(same_state)

        if pr is None:
            # For tracker tickets, the mill branch may have been deleted or
            # never had a PR.  Fall back to checking the tracked PR by URL.
            if ticket.source == SourceKind.ORPHANED_PR_CHECK:
                description = ctx.service.workspace(ticket).read_description()
                tracked_url = _extract_tracked_pr_url(description)
                if tracked_url:
                    try:
                        tracked = get_forge(
                            s, repo_config=ctx.repo_config
                        ).pr_status_by_url(url=tracked_url)
                    except Exception as exc:
                        log.warning(
                            "%s: tracked PR status check failed: %s",
                            ticket.id,
                            exc,
                        )
                        tracked = None
                    if tracked is not None:
                        if tracked.get("merged"):
                            return None, Outcome(
                                State.BLOCKED,
                                f"Tracked PR merged ({tracked_url}) — "
                                "reconcile pass will close",
                            )
                        if tracked.get("state") == "closed":
                            return None, Outcome(
                                State.BLOCKED,
                                f"Tracked PR closed ({tracked_url}) — "
                                "reconcile pass will close",
                            )
                        # Tracked PR resolved and is still OPEN — a
                        # legitimately-waiting foreign-PR tracker awaiting an
                        # external merge, NOT a dead lookup.  Re-poll
                        # indefinitely (the design before the no-PR spin
                        # guard) without touching the consecutive no-PR
                        # counter, which would otherwise BLOCK a live tracker
                        # with a misleading "branch never pushed" note.
                        return None, Outcome(same_state)
            if pr is None:
                # No PR found for the branch in the board-derived repo (and
                # no tracked-URL fallback applied).  Count consecutive
                # same-reason passes and escalate to BLOCKED past the
                # ceiling instead of silently re-polling the same dead
                # lookup forever — a cross-repo/meta deliver records the
                # real PR URL on the ticket, so a branch-keyed lookup
                # against the wrong repo can never succeed (observed
                # 2026-09-03: a meta ticket spun in IMPLEMENT_COMPLETE
                # > 26h on "No PR found for this branch").
                max_polls = s.merge_pr_missing_max_polls
                if max_polls:
                    artifacts_dir = ctx.service.workspace(ticket).artifacts_dir
                    if _next_consecutive(artifacts_dir, _PR_MISSING_COUNT) >= max_polls:
                        return None, Outcome(
                            State.BLOCKED,
                            f"no PR found for branch {branch!r} for {max_polls} "
                            "consecutive merge polls — the PR may live in a repo "
                            "other than this board's repo (check the recorded PR "
                            "URL on the ticket) or the branch was never pushed; "
                            "manual intervention required",
                        )
                log.info(
                    "%s: no PR found for branch %r (may be in a different repo) — "
                    "re-polling",
                    ticket.id,
                    branch,
                )
                return None, Outcome(same_state)
        # A PR was found — any previous consecutive no-PR streak is over.
        _reset_consecutive(
            ctx.service.workspace(ticket).artifacts_dir, _PR_MISSING_COUNT
        )
        if pr.get("merged"):
            if verify_merge:
                from robotsix_mill.stages import merge as _facade

                sha = pr.get("sha", "")
                repo_dir = _facade._workspace_repo_dir(ctx, ticket)
                target = target_branch_for(s, ctx.repo_config)
                if not _verify_merge_ancestor(repo_dir, sha, ticket.id, target):
                    log.warning(
                        "%s: PR reported merged but commit %s is not an ancestor of "
                        "origin/%s — falling back to IMPLEMENT_COMPLETE for investigation",
                        ticket.id,
                        sha[:8] if sha else "(none)",
                        target,
                    )
                    return None, Outcome(
                        State.IMPLEMENT_COMPLETE,
                        f"PR reported merged but merge not confirmed on origin/{target}: {pr.get('url', '')}",
                    )
            ctx.service.workspace(ticket).artifacts_dir.joinpath("merge.md").write_text(
                f"merged: {pr.get('url', '')}\n", encoding="utf-8"
            )
            self._cleanup_branch_on_done(ticket, ctx, branch)
            log.info("%s: PR merged → done", ticket.id)
            return None, Outcome(State.DONE, f"merged: {pr.get('url', '')}")
        if pr.get("state") == "closed":
            # A PR closed without merge normally means a human (or the
            # forge) rejected it — resumable BLOCKED. BUT when the branch
            # has no net diff vs the target (empty-after-rebase: main
            # already carries the change), there is nothing left to
            # merge and re-queueing would loop forever. Terminate DONE in
            # that genuine-no-op case. The net-diff check fetches origin
            # and fails safe to "has diff" → BLOCKED, so a real change is
            # never silently closed.
            if self._closed_pr_branch_is_empty(ticket, ctx, branch):
                log.info(
                    "%s: PR closed without merge and branch is empty vs target "
                    "→ DONE (already satisfied)",
                    ticket.id,
                )
                ctx.service.workspace(ticket).artifacts_dir.joinpath(
                    "merge.md"
                ).write_text(f"closed-empty: {pr.get('url', '')}\n", encoding="utf-8")
                self._cleanup_branch_on_done(ticket, ctx, branch)
                return None, Outcome(
                    State.DONE,
                    "already satisfied — PR closed with an empty branch (no "
                    f"changes to merge): {pr.get('url', '')}",
                )
            return None, Outcome(
                State.BLOCKED,
                f"PR closed without merge — resumable: {pr.get('url', '')}",
            )

        return pr, None

    def _closed_pr_branch_is_empty(
        self, ticket: Ticket, ctx: StageContext, branch: str
    ) -> bool:
        """Return True iff the ticket's branch has no net diff vs the target.

        Best-effort and fail-safe: returns False (→ keep BLOCKED) whenever
        emptiness cannot be positively confirmed (no workspace clone,
        branch ref missing, git error). Only a confirmed empty net diff
        vs ``origin/<target>`` returns True, so a PR that was closed while
        still carrying real changes is never silently marked DONE.
        """
        from robotsix_mill.stages import merge as _facade

        from ...scm.vcs import git_ops

        repo_dir = _facade._workspace_repo_dir(ctx, ticket)
        if repo_dir is None:
            return False
        repo_path = Path(repo_dir)
        # Resolve the branch ref: prefer the local branch, fall back to
        # HEAD only if the branch ref is unavailable.
        ref = branch if git_ops.branch_exists(repo_path, branch) else "HEAD"
        target = target_branch_for(ctx.settings, ctx.repo_config)
        try:
            return not git_ops.branch_has_net_diff(repo_path, target, ref=ref)
        except Exception:
            return False

    def _auto_merge_eligible(
        self,
        ticket: Ticket,
        ctx: StageContext,
        pr_head_sha: str | None = None,
        *,
        forge: Forge | None = None,
        pr: dict[str, Any] | None = None,
        skip_sensitive_path_check: bool = False,
    ) -> tuple[bool, str]:
        """Return ``(eligible, reason)`` for auto-merge.

        *eligible* is True when ALL of the following hold:
        1. Global ``settings.auto_merge_enabled`` is True
        2. ``settings.auto_merge_kill_switch`` is False
        3. ``settings.review_enabled`` is True
        4. Repo is NOT in ``settings.auto_merge_infra_denylist``
        5. PR author is the mill/chat agent (only when *forge* + *pr* given)
        6. No sensitive paths touched (only when *forge* + *pr* given,
           and *skip_sensitive_path_check* is False)

        When *forge* + *pr* are not provided, only config-only gates
        (1–4) are evaluated.  Provide both to enable the forge-dependent
        safety checks (5–6).  The review artifact is no longer required.

        *skip_sensitive_path_check* bypasses gate 6.  This lets callers
        that have already confirmed the diff was human-approved skip the
        sensitive-path check after a no-op rebase.

        The per-repo ``auto_merge_enabled`` toggle is NOT checked here —
        it controls routing (autonomous merge vs. human-in-the-loop), not
        whether mill is *allowed* to merge.

        *reason* explains the blocking condition when eligible is False.
        """
        s = ctx.settings
        rc = ctx.repo_config
        if rc is None:
            return False, "no repo config available"

        # --- Config-only gates (fast, no I/O) ---
        if not s.auto_merge_enabled:
            return False, "auto-merge disabled in global config"
        if s.auto_merge_kill_switch:
            return False, "auto-merge kill-switch is active"
        if not s.review_enabled:
            return False, "review gate disabled — human approval required"
        if rc.repo_id in s.auto_merge_infra_denylist:
            return False, f"repo {rc.repo_id!r} is on the infra denylist"

        # --- Forge-dependent safety gates ---
        if forge is not None and pr is not None:
            # 5. PR author must be the mill/chat agent.
            author = (pr or {}).get("author", "")
            if author:
                bot_logins = s.orphaned_pr_bot_logins or []
                if bot_logins:
                    allowed = set(bot_logins)
                else:
                    bot_login = forge.get_authenticated_user_login()
                    allowed = {bot_login} if bot_login else set()
                if allowed and author not in allowed:
                    return False, (
                        f"PR author {author!r} is not a trusted bot; "
                        f"allowed: {sorted(allowed)}"
                    )

            # 6. No sensitive paths touched.  Hits on the workflow glob are
            # content-gated: additive/config-only workflow diffs
            # (version/matrix bumps, dependabot config, test relocations,
            # lint tables, reusable-SHA pins) may auto-merge; destructive
            # ones (token/secret scope, required checks, deploy/release
            # targets, reusable-workflow removal) and any non-workflow
            # sensitive glob (secrets, .env) always block.
            if not skip_sensitive_path_check:
                files = _fetch_pr_files_with_retry(
                    forge, source_branch=ticket.branch or ""
                )
                if files is None:
                    # Fail-closed: only after bounded retries are exhausted
                    # does a failed fetch trigger the conservative verdict.
                    return False, "failed to fetch PR file list"
                sensitive = s.auto_merge_sensitive_globs or []
                workflow_hits: list[str] = []
                for f in files:
                    path = f.get("path", "")
                    for pattern in sensitive:
                        if fnmatch.fnmatch(path, pattern):
                            if pattern == _WORKFLOW_SENSITIVE_GLOB:
                                workflow_hits.append(path)
                            else:
                                return False, (
                                    f"sensitive path touched: {path!r} "
                                    f"(matched glob {pattern!r})"
                                )
                if workflow_hits:
                    additive, reason = self._workflow_diff_is_additive(ctx, ticket)
                    if not additive:
                        return False, (
                            f"sensitive path touched: {workflow_hits[0]!r} "
                            f"(matched glob {_WORKFLOW_SENSITIVE_GLOB!r}); "
                            f"content gate: {reason}"
                        )

        return True, "eligible"

    def _workflow_diff_is_additive(
        self, ctx: StageContext, ticket: Ticket
    ) -> tuple[bool, str]:
        """Return ``(True, reason)`` iff the PR's workflow diff is additive.

        Fetches ``git diff origin/<target>...HEAD`` for the workflow
        directory from the workspace clone and classifies it with the
        refine stage's content-aware workflow gate.  Any failure to
        obtain or verify the diff returns ``(False, reason)`` — the
        sensitive-path gate fails closed when the diff cannot be proven
        additive.
        """
        import subprocess as _subprocess

        from robotsix_mill.stages import merge as _facade

        from ...scm.vcs import git_ops
        from ..refine.helpers import workflow_change_review_kind

        repo_dir = _facade._workspace_repo_dir(ctx, ticket)
        if repo_dir is None:
            return False, "no workspace clone for workflow diff"
        repo_path = Path(repo_dir)
        target = target_branch_for(ctx.settings, ctx.repo_config)
        try:
            diff = git_ops._git(
                repo_path,
                "diff",
                "--no-color",
                f"origin/{target}...HEAD",
                "--",
                ".github/workflows/",
                timeout=60,
            )
        except (OSError, _subprocess.SubprocessError) as e:
            return False, f"workflow diff unavailable: {e}"
        if not diff.strip():
            return False, "workflow diff empty"
        kind = workflow_change_review_kind(diff)
        if kind == "destructive":
            return False, "destructive workflow change"
        # Structural workflow-YAML check: catches purely-additive
        # CI-hardening changes (new steps/jobs, new array/map entries)
        # that the keyword regex cannot see.  Any failure to fetch or
        # parse a file fails closed and falls back to the regex result.
        structural, structural_reason = self._workflow_yaml_diff_is_structural_additive(
            repo_path, target
        )
        if structural:
            return True, structural_reason
        if kind == "additive":
            return True, "additive/config-only workflow change"
        return False, "workflow change not proven additive/config-only"

    def _workflow_yaml_diff_is_structural_additive(
        self, repo_path: Path, target: str
    ) -> tuple[bool, str]:
        """Structurally classify the PR's changed workflow files.

        Reads the before/after content of every changed
        ``.github/workflows/**`` file from the workspace clone
        (``origin/<target>`` vs the working tree) and verifies the change
        is PURELY ADDITIVE / CONFIG-ONLY via
        ``workflow_diff_structural_kind``.  Returns ``(True, reason)``
        only when every changed file is proven additive; any fetch/parse
        failure or non-additive file returns ``(False, reason)`` so the
        caller falls back to the keyword regex classifier.
        """
        import subprocess as _subprocess

        from ...scm.vcs import git_ops
        from ..refine.helpers import workflow_diff_structural_kind

        try:
            names_raw = git_ops._git(
                repo_path,
                "diff",
                "--name-only",
                "-z",
                f"origin/{target}...HEAD",
                "--",
                ".github/workflows/",
                timeout=60,
            )
        except OSError, _subprocess.SubprocessError:
            return False, "workflow file list unavailable"
        changed = [p for p in names_raw.split("\0") if p]
        if not changed:
            return False, "no workflow files changed"
        for path in changed:
            try:
                before = git_ops._git(
                    repo_path, "show", f"origin/{target}:{path}", timeout=60
                )
            except OSError, _subprocess.SubprocessError:
                before = ""  # new file (absent on origin/<target>)
            try:
                after = (repo_path / path).read_text()
            except OSError:
                after = ""  # deleted file
            fkind = workflow_diff_structural_kind(before, after)
            if fkind == "destructive":
                return False, f"{path}: workflow file removed"
            if fkind != "additive":
                return False, f"{path}: not proven purely additive/config-only"
        return True, "structural: purely additive/config-only workflow change"
