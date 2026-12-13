"""Implementation-logic mixin: agent invocation, single pass, test/result evaluation."""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ...agents import coding
from ...agents.coding import AgentBudgetError, AgentRunError
from ...agents.coordinating import ValidationResult
from ...agents.runners.pass_runner import persist_memory
from ...agents.testing import smoke_paths_match
from ...config import Settings, target_branch_for
from ...config.repo_settings import load_repo_smoke_command
from ...core.models import Ticket
from ...core.states import State
from ...runtime.tracing import bump_phase_counter, trace_phase
from ...scm.vcs import git_ops
from .. import short_circuit_verify
from ..base import Outcome, StageContext
from ..pause import (
    acknowledge_unanswered_threads,
    save_conversation_state,
)
from ._base import _ImplementStageBase
from ._checkpoint import ImplementCheckpoint, clear_implement_checkpoint
from ._no_change import _run_no_change_contradiction_check
from ._shared import (
    _AgentRunOutcome,
    _ImplementContext,
    _is_config_only_change,
    _is_rename_only_change,
    _is_spec_exact_edits,
    _is_trivial_config_only_change,
    _should_skip_test_gate,
    _SinglePassResult,
    log,
)
from .implementation_editing import _ImplementationEditingMixin
from .stale_path_gate import run_stale_path_gate

# Feedback prefix for the deferred-spec-items re-prompt; seeing it on the
# incoming feedback means the agent already had its one retry.
_SPEC_DEFERRED_MARKER = "[SPEC-DEFERRED]"

# Artifact listing verification steps the sandbox could not run (no Docker
# daemon, …); deliver appends them to the PR body under "Verification
# delegated to CI".
_DELEGATED_VERIFICATION_FILENAME = "delegated_verification.json"

# Fallback for agents that put a sandbox-unrunnable verification step in
# ``deferred_spec_items`` instead of ``deferred_verification_items``. Kept
# narrow: only image build/run checks the sandbox has no daemon for.
_VERIFICATION_ONLY_RE = re.compile(
    r"docker\s+(?:build|run|compose\s+up)\b"
    r"|no\s+docker\s+daemon"
    r"|\brebuild\b.{0,40}\bimage\b"
    r"|\bimage\b.{0,40}\b(?:still\s+)?(?:builds|starts)\b",
    re.IGNORECASE,
)
# …and the item must read as a check, not as work ("add a docker build
# step to CI" is an unimplemented edit, not a verification).
_VERIFICATION_VERB_RE = re.compile(
    r"\b(?:check|checks|verify|confirm|rebuild|no\s+docker\s+daemon)\b",
    re.IGNORECASE,
)


def _is_verification_only(item: str) -> bool:
    """True when a deferred item is only a sandbox-unrunnable image check."""
    return bool(
        _VERIFICATION_ONLY_RE.search(item) and _VERIFICATION_VERB_RE.search(item)
    )


# ---------------------------------------------------------------------------
# Post-summary verification gate
# ---------------------------------------------------------------------------

# Verbs the implement agent's free-text summary uses when it claims to have
# produced a file.  Only path-shaped tokens are extracted, so phrases like
# "added a test" or "created a helper" never match.
# The verb must not be the tail of a hyphenated compound: "glibc-generated
# lockfile" and "CI-generated artifact" describe something that already
# exists, not a claim to have produced it.  The gap between verb and path
# must not cross a clause boundary (``.``/``;``/em dash) either — without
# that, a verb binds to a path in an unrelated sentence 80 characters away.
_CLAIM_PATH_RE = re.compile(
    r"""
    (?<![-\w])(?:created|registered|added|wrote|written|generated)\b
    (?:(?!\.\s)[^\n`;\u2014]){0,80}?
    (?P<path>`[^`\n]+`|[\w./-]+\.(?:md|py|yaml|yml|toml|json|js|css|ts|sh|txt)|Dockerfile|Makefile)
    """,
    re.IGNORECASE | re.VERBOSE,
)

# "added X to Y" / "registered X in Y" — the file path appears after a
# prepositional phrase rather than immediately after the verb.  Captures
# things like "added a `repo: local` hook `check-trivyignore-expiry`
# to `.pre-commit-config.yaml`".
_CLAIM_X_TO_Y_RE = re.compile(
    r"""
    (?<![-\w])(?:added|registered)\b                 # trigger verb
    (?:(?!\.\s)[^\n;\u2014]){0,80}?                   # descriptive noun phrase (may include backtick-delimited tokens)
    \b(?:to|in|into|under)\s+                        # preposition
    (?P<path>`[^`\n]+`|[\w./-]+\.\w+|Dockerfile|Makefile)  # the actual path
    """,
    re.IGNORECASE | re.VERBOSE,
)

# Common config/build files that have no file extension but are valid
# repo-relative paths (used by _looks_like_path).
_COMMON_EXTLESS_PATHS: frozenset[str] = frozenset(
    {
        "Dockerfile",
        "Makefile",
        "docker-compose",
        "docker-compose.yml",
        "docker-compose.yaml",
    }
)


def _looks_like_path(token: str) -> bool:
    """Return True when *token* is a plausible repo-relative file path."""
    # A backtick span holding whitespace is an inline command or a route,
    # not a path: `uv export --format cyclonedx1.5 -o sbom.cdx.json` and
    # `GET /wallet/value` both otherwise pass the checks below.
    if token != token.strip() or any(c.isspace() for c in token):
        return False
    if "/" in token or "\\" in token:
        return True
    if bool(re.search(r"\.\w{1,8}$", token)):
        return True
    # Allow common extensionless config/build files.
    return token in _COMMON_EXTLESS_PATHS


def _resolve_claimed_path(repo_dir: Path, raw: str) -> Path | None:
    """Resolve a claimed path against *repo_dir*, applying the ``src/``-prefixed
    fallback the read tools use (see AGENT.md's module-taxonomy note).

    A summary often names a module by its import path
    (``robotsix_mill/core/x.py``) while the file actually lives under
    ``src/robotsix_mill/core/x.py``.  Probe the literal path first, then the
    ``src/``-prefixed candidate, and return the first that exists — ``None``
    only when every resolution is genuinely absent.
    """
    candidates = [repo_dir / raw]
    if not raw.startswith("src/"):
        candidates.append(repo_dir / "src" / raw)
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def _verify_summary_claims(
    summary: str,
    repo_dir: Path,
    ticket_id: str,
    target_branch: str = "main",
) -> list[str]:
    """Return repo-relative paths claimed in *summary* but missing on disk.

    The implement agent's free-text summary sometimes claims it "created" or
    "registered" files that never landed on disk.  Parse those claims and check each
    against *repo_dir* so the stage can re-prompt instead of accepting a
    hallucinated completion.

    When a claimed path already exists on disk (not a new file), the check
    also cross-references ``git diff --stat origin/{target_branch}`` to
    ensure the branch actually modified that file — preventing false
    acceptances when the agent claims it "added X to Y" but made no diff.
    """
    missing: list[str] = []

    # Collect paths from the direct verb-followed-by-path pattern.
    claimed_paths: list[str] = []
    for match in _CLAIM_PATH_RE.finditer(summary or ""):
        raw = match.group("path").strip().strip("`\"'").rstrip(".,;:)'\"")
        if not raw or not _looks_like_path(raw):
            continue
        claimed_paths.append(raw)

    # Collect paths from the "added X to Y" prepositional pattern.
    for match in _CLAIM_X_TO_Y_RE.finditer(summary or ""):
        raw = match.group("path").strip().strip("`\"'").rstrip(".,;:)'\"")
        if not raw or not _looks_like_path(raw):
            continue
        if raw not in claimed_paths:
            claimed_paths.append(raw)

    # A gitignored path can never show up in a diff, so the cross-check
    # below would flag every claim touching one (vendored trees, build
    # output, a `.gitignore` entry named in the summary).  Drop them.
    if claimed_paths:
        ignored = set(git_ops.ignored_paths(repo_dir, claimed_paths))
        claimed_paths = [p for p in claimed_paths if p not in ignored]

    # Check each claimed path against the filesystem and git diff.
    changed_files: set[str] | None = None
    for raw in claimed_paths:
        file_path = _resolve_claimed_path(repo_dir, raw)
        if file_path is None:
            # A bare file name ("Created 18 tests in test_utils.py") is
            # how the agent usually refers to a file it just wrote; it is
            # not a claim that the file sits at the repo root.  Resolve it
            # against the files this branch actually touched (committed,
            # staged, or untracked) before calling it hallucinated —
            # robotsix-invest dea0 blocked twice over
            # ``tests/robotsix_invest/test_utils.py`` that was on disk.
            if "/" not in raw and "\\" not in raw:
                if changed_files is None:
                    changed_files = _collect_changed_files(repo_dir, target_branch)
                if changed_files and any(
                    Path(changed).name == raw for changed in changed_files
                ):
                    continue
            missing.append(raw)
        elif file_path.is_dir():
            # A directory is never named in ``--name-only`` output, so the
            # diff cross-check cannot say anything about it.  Existing on
            # disk is all we can verify.
            continue
        else:
            # Existing file claimed as modified — verify it actually
            # has a working-tree or branch diff.  When the git diff is
            # unavailable (no git repo, no HEAD) we skip the check.
            if changed_files is None:
                changed_files = _collect_changed_files(repo_dir, target_branch)
            if changed_files is not None:
                # A claim naming the file by import path resolves under
                # ``src/``; the branch diff names the on-disk path, so check
                # both forms.
                resolved_rel = file_path.relative_to(repo_dir).as_posix()
                if raw not in changed_files and resolved_rel not in changed_files:
                    missing.append(raw)

    return missing


def _collect_changed_files(repo_dir: Path, target_branch: str) -> set[str] | None:
    """Return every file with an uncommitted change or a branch-introduced
    diff relative to ``origin/{target_branch}``.

    Combines ``git diff --name-only origin/{b}...HEAD`` (committed
    branch-introduced changes) and ``git diff --name-only HEAD``
    (working-tree changes).

    Returns ``None`` when git diff is not available (no git repo, no HEAD,
    or target branch ref not found).
    """
    from ...scm.vcs import git_ops

    try:
        # First check whether origin/{target_branch} ref exists.
        ref = f"origin/{target_branch}"
        try:
            git_ops._git(repo_dir, "rev-parse", "--verify", ref)
        except Exception:
            log.debug(
                "_collect_changed_files: ref %s not found in %s — "
                "treating as no-git-diff available",
                ref,
                repo_dir,
            )
            return None

        introduced = git_ops.introduced_files(repo_dir, target_branch)
        return set(introduced)
    except Exception:
        log.warning(
            "_collect_changed_files: could not compute git diff for %s "
            "against origin/%s — treating as no-git-diff available",
            repo_dir,
            target_branch,
            exc_info=True,
        )
        return None


class ImplementationLogicMixin(_ImplementationEditingMixin, _ImplementStageBase):
    """Agent-driven coding passes for :class:`ImplementStage`.

    Special-case edit handlers (:class:`_verify_repo_changes`,
    :class:`_handle_rename_only_change`, :class:`_handle_spec_exact_edits`,
    :class:`_find_insertion_point`) are provided by
    :class:`._implementation_editing._ImplementationEditingMixin`.
    """

    @classmethod
    def _select_agent_level(
        cls,
        ic: _ImplementContext,
        settings,
        repo_dir: Path,
        target_branch: str,
    ) -> int | None:
        """Pick the cheaper level-1 model for simple tickets, or bypass LLM
        entirely for trivial config-only, rename-only, and spec-exact-code
        tickets.

        Returns ``-2`` for:
        * a trivial config-only addition — every changed file is
          config-only, the total delta is ≤ 40 lines, and at least one
          file is new (a fresh presence/config file).  Bypass the LLM
          coordinator entirely; apply deterministically.

        Returns ``-1`` for:
        * a spec-exact-code ticket — the description contains fenced code
          blocks with file paths referencing existing files, so edits can
          be applied deterministically without an LLM.

        Returns ``0`` for:
        * a rename-only change (every non-rename change is a config/doc
          stub or zero-delta file) — bypass the LLM coordinator entirely.

        Returns ``1`` for:
        * a no-change-needed re-check (the previous attempt already
          concluded ``no_change_needed`` — pure re-check with the flash
          model); or
        * a config/docs-only ticket (every changed file is ``.md``,
          ``.yaml``, ``.toml``, etc. — no code to test).

        Returns ``None`` otherwise (keep the default level-2 model).

        The LLM-bypass levels (``-2``, ``-1``, ``0``) are suppressed whenever
        ``ic.feedback`` is set: they cannot act on reviewer feedback, so
        taking one on a sendback re-emits the rejected diff unchanged.
        """
        prev = (ic.previous_attempt_summary or "") + (ic.feedback or "")
        if "no change needed" in prev.lower():
            return 1

        # A reviewer sendback carries specific requested changes. The three
        # LLM-bypass levels below (-2, 0, -1) re-derive their edit from what is
        # already in the working tree and never read ``feedback``, so on a
        # sendback they reproduce the exact diff the reviewer just rejected:
        # review sends it back, implement bypasses again, and the ticket burns
        # its cycle ceiling and blocks. That loop was the largest blocked class
        # on the board after the refine fix — four tickets, each with a review
        # asking for a concrete edit and four identical "trivial config-only
        # addition" passes that never made it.
        #
        # Level 1 stays reachable: it is a real (cheaper) LLM pass, so it can
        # act on the feedback.
        has_feedback = bool((ic.feedback or "").strip())

        if not has_feedback and _is_trivial_config_only_change(repo_dir, target_branch):
            return -2
        if _is_config_only_change(repo_dir, target_branch):
            return 1
        if not has_feedback and _is_rename_only_change(repo_dir, target_branch):
            return 0
        if not has_feedback and _is_spec_exact_edits(ic.spec, repo_dir):
            # Sentinel check: if a prior spec-exact attempt already
            # failed (no edits applied), fall through to the LLM path
            # instead of re-entering the same doomed deterministic path.
            if ic.previous_attempt_summary and ic.previous_attempt_summary.startswith(
                "spec-exact bypass: failed"
            ):
                return None
            return -1
        return None

    @staticmethod
    def _make_ci_log_fetch_fn(ctx: StageContext) -> Callable[[int, bool], str]:
        """Build the host-side forge probe the agent's ``fetch_ci_logs``
        tool calls.

        Returns a closure that calls ``forge.fetch_workflow_job_logs()``
        for a given run id and *full_log* flag.  The closure is lazy — the
        forge is resolved only when the agent actually invokes the tool —
        so wiring it for every implement pass (including non-CI tickets or
        boards without a GitHub forge) is cheap and side-effect-free.  This
        lets implement autonomously pull a failing ``security-audit`` run's
        logs to extract an OSV advisory id, which the sandbox cannot
        reproduce (api.osv.dev is not reachable from the agent's network).
        """

        def fetch_fn(run_id: int, full_log: bool) -> str:
            from ...scm.forge import get_forge

            forge = get_forge(ctx.settings, repo_config=ctx.repo_config)
            return forge.fetch_workflow_job_logs(run_id=run_id, full_log=full_log)

        return fetch_fn

    @classmethod
    def _invoke_implement_agent(
        cls,
        ctx: StageContext,
        ticket: Ticket,
        repo_dir: Path,
        branch: str,
        settings,
        ic: _ImplementContext,
        language_instructions: str,
        agent_level: int | None,
        resume_history: list[Any] | None,
        extra_roots: list[Path] | None,
        memory_board_id: str,
        ws=None,  # Workspace — needed for save_conversation_state on budget error
        target_branch: str = "main",
    ) -> _AgentRunOutcome:
        """Invoke ``coding.run_implement_agent`` and capture caught errors.

        Returns an ``_AgentRunOutcome`` whose mutually-exclusive
        ``success`` / ``failure`` fields let the orchestrator early-return
        cleanly on budget / agent-error paths without duplicating control
        flow.  ``success`` holds the raw 7-tuple from
        ``run_implement_agent``; ``failure`` holds the
        ``_SinglePassResult`` already finalized for return.
        """
        # --- budget-cap checkpoint --------------------------------------
        # Persist completed tool-call steps as the pass runs so a resume
        # after the tool-call cap skips already-done work instead of
        # restarting from scratch.  One fresh checkpoint per pass: clear any
        # prior one (the ``_implement_loop`` resume detection already read
        # it at ``attempt == 1`` before this method runs) and build a new
        # one for this pass.  When the coordinator is disabled from
        # checkpointing (tiny cap), the object is inert — no file is
        # written and pydantic-ai's plain ``UsageLimitExceeded`` still
        # pauses the pass.
        # Effective tool-call cap: the default coordinator_max_tool_calls
        # unless this ticket carries a per-ticket override, in which case it
        # is min(override, hard_cap). Computed here so the budget-cap handler
        # below can surface it even when checkpointing is disabled.
        from .._coordinator_cap import effective_coordinator_max_tool_calls

        max_tool_calls = effective_coordinator_max_tool_calls(settings, ticket)
        checkpoint: ImplementCheckpoint | None = None
        if ws is not None:
            clear_implement_checkpoint(ws)
            checkpoint = ImplementCheckpoint(
                ws=ws,
                ticket_id=ticket.id,
                goal=ic.spec,
                feedback=ic.feedback,
                memory=ic.memory_text,
                reference_files=ic.reference_files,
                previous_attempt_summary=ic.previous_attempt_summary,
                max_tool_calls=max_tool_calls,
            )
        try:
            result = coding.run_implement_agent(
                settings=settings,
                repo_dir=repo_dir,
                spec=ic.spec,
                feedback=ic.feedback,
                memory=ic.memory_text,
                reference_files=ic.reference_files,
                previous_attempt_summary=ic.previous_attempt_summary,
                board_id=memory_board_id,
                current_ticket_id=ticket.id,
                message_history=resume_history,
                language_instructions=language_instructions,
                extra_roots=extra_roots,
                level=agent_level,
                sandbox_image=ctx.repo_config.sandbox_image
                if ctx.repo_config
                else None,
                target_branch=target_branch,
                ci_log_fetch_fn=cls._make_ci_log_fetch_fn(ctx),
                checkpoint=checkpoint,
            )
        except AgentBudgetError as e:
            # Auto-split fallback: a ticket that keeps exhausting the
            # tool-call budget despite checkpoint/resume is genuinely too
            # large for one pass. After the configured number of budget-cap
            # pauses, split it into independently-shippable epic children
            # (reusing epic-breakdown) and retire the parent as an epic
            # instead of looping resume→cap→block forever.
            from .budget_cap_autosplit import maybe_autosplit_on_budget_cap

            split_outcome = maybe_autosplit_on_budget_cap(
                ctx,
                ticket,
                repo_dir,
                branch,
                target_branch,
                ic.spec,
            )
            if split_outcome is not None:
                return _AgentRunOutcome(
                    failure=_SinglePassResult(
                        next_action="return",
                        outcome=split_outcome,
                    )
                )
            if e.conversation_state is not None and ws is not None:
                save_conversation_state(ws, e.conversation_state, "implement")
            cls._finalize(
                ctx,
                ticket,
                repo_dir,
                branch,
                f"budget cap hit: {e}",
                ok=False,
                extra_roots=extra_roots,
            )
            # Surface the effective cap (and any per-ticket override) in the
            # block note so operators can see why the ticket ran to its cap.
            override = getattr(ticket, "coordinator_max_tool_calls_override", None)
            cap_note = f" (effective tool-call cap {max_tool_calls}"
            cap_note += (
                f", per-ticket override {override})" if override is not None else ")"
            )
            return _AgentRunOutcome(
                failure=_SinglePassResult(
                    next_action="return",
                    outcome=Outcome(
                        State.BLOCKED,
                        f"agent budget cap — resumable (move to READY): {e}{cap_note}",
                    ),
                )
            )
        except AgentRunError as e:
            # If the original cause is a transient infra failure
            # (OpenRouter timeout, 5xx, 429, disk-full, …), re-raise
            # the typed cause so the worker's classify_stage_error
            # picks it up and schedules a retry-with-backoff via
            # set_retry_state.  Do NOT call _finalize first — that
            # would persist a spec fingerprint and poison the next
            # pass with a false "spec unchanged" block.
            #
            # Classify the AgentRunError ITSELF as well as its typed
            # cause: ``coding.run_implement_agent`` did not always attach
            # one (the dual primary+fallback failure raised with a bare
            # string), and an unclassified error fell straight through to
            # the spec-determined path below — recording a fingerprint for
            # what was a provider outage.
            from ...runtime.transient_errors import (
                classify_stage_error,
                is_insufficient_credit,
                is_provider_failure,
                parse_credit_shortfall,
            )

            candidates: list[BaseException] = [e]
            if e.cause is not None:
                candidates.insert(0, e.cause)

            for cand in candidates:
                if is_insufficient_credit(cand):
                    from ...runtime.credit_status import record_low_credit

                    detail = parse_credit_shortfall(cand)
                    record_low_credit(detail=detail)
                    break

            if any(classify_stage_error(c) == "transient" for c in candidates):
                raise (e.cause if e.cause is not None else e) from e

            # A provider / model-configuration failure (invalid model id,
            # token cap hit before any output, output retries exhausted)
            # is not a spec-determined outcome: the model never answered.
            # Block, but WITHOUT a spec fingerprint, so resume-blocked
            # actually re-runs the attempt once the provider is fixed.
            provider_failure = any(is_provider_failure(c) for c in candidates)
            cls._finalize(
                ctx,
                ticket,
                repo_dir,
                branch,
                f"agent error: {e}",
                ok=False,
                extra_roots=extra_roots,
                transient=provider_failure,
            )
            note = f"agent error — resumable: {e}"
            if provider_failure:
                note += (
                    " [provider/model failure — no spec fingerprint recorded; "
                    "resume-blocked re-runs the attempt once the model "
                    "configuration is fixed]"
                )
            return _AgentRunOutcome(
                failure=_SinglePassResult(
                    next_action="return",
                    outcome=Outcome(State.BLOCKED, note),
                )
            )
        return _AgentRunOutcome(success=result)

    @classmethod
    def _persist_pass_artifacts(
        cls,
        ws,
        ticket: Ticket,
        ic: _ImplementContext,
        summary: str,
        ref_files: list[str] | None,
        updated_memory: str,
        settings,
        memory_board_id: str,
    ) -> tuple[list[Any] | None, str | None]:
        """Persist memory, ``reference_files.json`` and ``implement_summary.md``."""
        # The agent pass completed without hitting the tool-call cap — the
        # per-pass budget checkpoint is no longer a resume point.  Clear it
        # so a later re-implement doesn't mistake the stale file for a
        # budget-cap resume.  (On a cap the AgentBudgetError path returns
        # before this method runs, so the finalized checkpoint survives.)
        clear_implement_checkpoint(ws)
        if updated_memory:
            persist_memory(
                settings.memory_file_for("implement", memory_board_id),
                updated_memory,
            )

        # Build updated reference_files for the context.
        updated_ref_files = ic.reference_files
        if ref_files:
            updated_ref_files = [{"path": p} for p in ref_files]
            try:
                ref_path = ws.artifacts_dir / "reference_files.json"
                ref_path.write_text(
                    json.dumps(updated_ref_files, indent=2),
                    encoding="utf-8",
                )
            except OSError:
                log.warning(
                    "%s: failed to write reference_files.json",
                    ticket.id,
                    exc_info=True,
                )

        # Persist summary for <previous_attempt> injection on retry.
        updated_prev_summary = ic.previous_attempt_summary
        try:
            (ws.artifacts_dir / "implement_summary.md").write_text(
                summary,
                encoding="utf-8",
            )
            updated_prev_summary = summary
        except OSError:
            log.warning(
                "%s: failed to write implement_summary.md",
                ticket.id,
                exc_info=True,
            )

        return updated_ref_files, updated_prev_summary

    @classmethod
    def _run_deferred_spec_gate(
        cls,
        ticket: Ticket,
        deferred_spec_items: list[str],
        ic: _ImplementContext,
        updated_ref_files: list[Any] | None,
        updated_prev_summary: str | None,
        new_msgs: bytes | None,
        deferred_verification_items: list[str] | None = None,
        artifacts_dir: Path | None = None,
    ) -> _SinglePassResult | None:
        """Keep a knowingly-partial implementation out of code review.

        Returns ``None`` when the agent deferred nothing, or when every
        deferred item is a verification step the sandbox cannot run
        (``deferred_verification_items`` plus ``deferred_spec_items``
        matching :func:`_is_verification_only`). Those are written to
        ``artifacts_dir`` so deliver lists them in the PR body for CI to
        run. Otherwise the first time it re-prompts with a
        ``[SPEC-DEFERRED]`` feedback block listing the unimplemented
        items. If the agent defers items again on that re-prompt, the
        ticket is blocked for human review.
        """
        all_items = [i.strip() for i in deferred_spec_items if i and i.strip()]
        items = [i for i in all_items if not _is_verification_only(i)]
        verification = [
            i.strip() for i in (deferred_verification_items or []) if i and i.strip()
        ] + [i for i in all_items if _is_verification_only(i)]
        if not items:
            if verification:
                log.info(
                    "%s: verification delegated to CI — %s",
                    ticket.id,
                    "; ".join(verification),
                )
                if artifacts_dir is not None:
                    try:
                        (artifacts_dir / _DELEGATED_VERIFICATION_FILENAME).write_text(
                            json.dumps(verification, indent=2), encoding="utf-8"
                        )
                    except OSError:
                        log.warning(
                            "%s: failed to write %s",
                            ticket.id,
                            _DELEGATED_VERIFICATION_FILENAME,
                            exc_info=True,
                        )
            return None
        listing = "; ".join(items)
        if (ic.feedback or "").startswith(_SPEC_DEFERRED_MARKER):
            log.warning(
                "%s: spec items still deferred after re-prompt — %s; blocking",
                ticket.id,
                listing,
            )
            return _SinglePassResult(
                next_action="return",
                outcome=Outcome(
                    State.BLOCKED,
                    "implementation incomplete — agent deferred spec items "
                    f"after retry (needs human review): {listing}",
                ),
            )
        log.warning(
            "%s: agent deferred spec items — %s; re-prompting",
            ticket.id,
            listing,
        )
        feedback = (
            f"{_SPEC_DEFERRED_MARKER} Your previous pass left these spec "
            f"requirements unimplemented: {listing}. Implement them now. "
            "If one truly cannot be done, list it again in "
            "deferred_spec_items; the ticket will then block for human "
            "review."
        )
        return _SinglePassResult(
            next_action="retry",
            feedback=feedback,
            ic=_ImplementContext(
                spec=ic.spec,
                memory_text=ic.memory_text,
                reference_files=updated_ref_files,
                file_map=ic.file_map,
                feedback=feedback,
                previous_attempt_summary=updated_prev_summary,
                open_thread_ids=ic.open_thread_ids,
            ),
            new_msgs=new_msgs,
        )

    @classmethod
    def _run_summary_verification(
        cls,
        ticket: Ticket,
        repo_dir: Path,
        summary: str,
        ic: _ImplementContext,
        updated_ref_files: list[Any] | None,
        updated_prev_summary: str | None,
        new_msgs: bytes | None,
        target_branch: str = "main",
    ) -> _SinglePassResult | None:
        """Verify the summary's claimed artifacts exist on disk.

        Returns ``None`` when every claim checks out (the pass may proceed),
        or a ``_SinglePassResult`` to return directly: a single ``retry``
        re-prompt on the first failure, and a ``return`` with ``BLOCKED`` on
        the second consecutive failure (the ``[VERIFY]`` feedback marker
        tells us we already re-prompted once).
        """
        missing = _verify_summary_claims(
            summary,
            repo_dir,
            ticket.id,
            target_branch=target_branch,
        )
        if not missing:
            return None

        missing_text = ", ".join(missing)
        feedback = (
            f"[VERIFY] Verification failed: {missing_text} was claimed "
            "but does not exist on disk — fix and retry."
        )
        if (ic.feedback or "").startswith("[VERIFY]"):
            # Only a path that is absent from the worktree entirely proves a
            # hallucinated completion.  A path that exists but carries no
            # branch diff is usually the summary *naming* a file it did not
            # need to touch — "created the actions that bump.yml references",
            # "registered release-please-config.json in docs/modules.yaml" —
            # and blocking on that strands a ticket whose work did land.
            # Re-prompt once (above), then accept with a warning.
            absent = [p for p in missing if _resolve_claimed_path(repo_dir, p) is None]
            if not absent:
                log.warning(
                    "%s: summary names %s without a branch diff, but every "
                    "claimed path exists on disk — accepting the pass",
                    ticket.id,
                    missing_text,
                )
                return None
            log.warning(
                "%s: summary verification failed again — %s; blocking",
                ticket.id,
                ", ".join(absent),
            )
            return _SinglePassResult(
                next_action="return",
                outcome=Outcome(
                    State.BLOCKED,
                    f"summary verification failed after retry: {', '.join(absent)}",
                ),
            )

        log.warning(
            "%s: summary verification failed — %s; re-prompting",
            ticket.id,
            missing_text,
        )
        # The re-prompt carries NO previous_attempt_summary: _implement_loop
        # feeds it a compact resume history (build_compact_resume_message_history)
        # built from the very pass whose summary failed verification, so the
        # prior summary already travels inside that history.  Re-injecting the
        # full structured-summary JSON here would duplicate it on every
        # [VERIFY] re-prompt turn.
        verify_ic = _ImplementContext(
            spec=ic.spec,
            memory_text=ic.memory_text,
            reference_files=updated_ref_files,
            file_map=ic.file_map,
            feedback=feedback,
            previous_attempt_summary=None,
            open_thread_ids=ic.open_thread_ids,
        )
        return _SinglePassResult(
            next_action="retry",
            feedback=feedback,
            ic=verify_ic,
            new_msgs=new_msgs,
        )

    @classmethod
    def _evaluate_test_results(
        cls,
        ctx: StageContext,
        ticket: Ticket,
        repo_dir: Path,
        branch: str,
        settings,
        ic: _ImplementContext,
        new_ic: _ImplementContext,
        summary: str,
        ref_files: list[str] | None,
        new_msgs,
        no_change_needed: bool,
        no_change_rationale: str,
        resuming: bool,
        attempt: int,
        max_iters: int,
        extra_roots: list[Path] | None,
        head_before: str | None = None,
    ) -> _SinglePassResult:
        """Run the test gate, apply ``ValidationResult.decide``, route the pass."""
        target = target_branch_for(settings, ctx.repo_config)
        from robotsix_mill.stages import implement as _facade

        ticket_summary = (ic.spec or ticket.title or "")[:200]
        # Time the whole test-suite execution (unit gate + optional smoke)
        # under the ``test_gate`` phase — the sandboxed suite runs are a prime
        # implement-latency suspect.  Kept out of ``finalize`` so the two
        # phases never double-count.
        with trace_phase("test_gate"):
            skip, skip_diag = _should_skip_test_gate(
                repo_dir, target, settings, ticket_summary
            )
            if skip:
                passed, diag = True, skip_diag
            else:
                passed, diag = _facade.run_test_agent(
                    settings=settings,
                    repo_dir=repo_dir,
                    repo_config=ctx.repo_config,
                )
            # --- path-scoped smoke gate (runs ONLY after unit tests pass) ---
            # No point smoking a red build; a smoke failure folds into the
            # SAME passed/diag → ValidationResult.decide machinery as a test
            # failure (retry while iterations remain, escalate on the last,
            # transient-retry on sandbox-unavailable). Strictly opt-in: skipped
            # entirely unless a smoke command is set (repo file wins over the
            # global fallback), and skipped when the ticket's introduced
            # files don't match the repo's smoke_paths globs.
            passed, diag = cls._run_smoke_gate(
                ctx, ticket, repo_dir, target, settings, passed, diag
            )
        if not passed and diag.startswith("sandbox unavailable"):
            # "sandbox unavailable" means the sandbox container could not be
            # launched (docker run failed — e.g. the docker-py auto-remove
            # race that surfaces as "No such container"): infrastructure, not
            # a defect in the ticket's work. Raise it as a transient
            # SandboxError so the worker's classify_stage_error schedules a
            # retry-with-backoff instead of parking the ticket in BLOCKED for
            # a human. Do NOT _finalize first — that would persist a spec
            # fingerprint and poison the next pass with a false "spec
            # unchanged" block (same reasoning as the AgentRunError transient
            # path above).
            from ...sandbox import SandboxError

            raise SandboxError(diag)

        decision = ValidationResult.decide(
            passed=passed,
            iterations=attempt,
            max_iters=max_iters,
            feedback=diag,
        )

        if decision.next_action == "proceed":
            # ``no_change_needed`` → DONE works on both fresh runs and
            # resumes. The agent's signal that the spec is already
            # satisfied is meaningful regardless of how we got here; in
            # fact the resume case is exactly the bc-check
            # "remove-dead-X" flavour where a human unblocked the
            # ticket precisely because they suspect the work was
            # already landed by a sibling.
            #
            # Guard against a resume-case false positive: when the
            # branch carries commits ahead of ``origin/main`` (the
            # agent's previous iterations already produced the diff),
            # routing to DONE silently strands that work in the
            # workspace — it never reaches deliver, no PR is opened.
            # The guard lives inside _detect_no_change_contradiction:
            # the "resuming with clean working tree, branch ahead of
            # target" path now returns None (proceed to deliver) instead
            # of routing to DONE.
            # --- no-change contradiction detection ---
            # Two branches: (a) agent explicitly signalled no_change_needed,
            # (b) empty diff on a fresh run.  Both route through the same
            # edit-claim / gitignored-edit / formatter-reverted guards.
            no_change_result = cls._detect_no_change_contradiction(
                ctx,
                ticket,
                repo_dir,
                branch,
                settings,
                summary,
                ic.spec or "",
                ref_files,
                new_msgs,
                no_change_needed,
                no_change_rationale,
                resuming,
                target,
                extra_roots,
                attempt=attempt,
                max_iters=max_iters,
                new_ic=new_ic,
            )
            if no_change_result is not None:
                return no_change_result
            # --- per-claimed-file & zero-tool-call guards ---
            verify_result = cls._verify_repo_changes(
                ctx,
                ticket,
                repo_dir,
                branch,
                settings,
                summary,
                ref_files,
                new_msgs,
                new_ic,
                ic,
                target,
                extra_roots,
                resuming,
                attempt,
                max_iters,
                head_before=head_before,
            )
            if verify_result is not None:
                return verify_result

            # --- post-agent thread acknowledgment ---
            if ic.open_thread_ids and ic.feedback:
                acknowledge_unanswered_threads(ctx, ticket, ic.open_thread_ids)
            cls._finalize(
                ctx,
                ticket,
                repo_dir,
                branch,
                summary,
                ok=True,
                reference_files=ref_files,
                extra_roots=extra_roots,
            )
            next_state = (
                State.CODE_REVIEW if settings.review_enabled else State.DOCUMENTING
            )
            # Same-state step event so implement gets its own visible
            # row in history. Without this, the ticket's history shows
            # `ready -> code_review` (or `ready -> documenting`) and
            # the implement summary lives on the code_review/documenting
            # row — fine on inspection, but the row reads as the
            # downstream stage rather than what implement just did.
            # The downstream Outcome's note is a short stage-name
            # marker; the full summary lives on the step event (and
            # in artifacts/implement.md).
            ctx.service.add_step_event(
                ticket.id,
                f"implement: {summary[:400]}",
            )
            next_note = (
                "code review starting"
                if next_state is State.CODE_REVIEW
                else "documenting starting"
            )
            # Increment the ticket-lifetime implement-cycle counter
            # so the convergence backstop in phase_coordinator can
            # catch a runaway implement↔review loop.
            if next_state is State.CODE_REVIEW:
                ctx.service.set_implement_cycles(ticket.id, ticket.implement_cycles + 1)
            return _SinglePassResult(
                next_action="proceed",
                outcome=Outcome(next_state, next_note),
            )

        if decision.next_action == "escalate":
            # If the terminal diagnosis is transient/environmental (an
            # ENV-ERROR or a sandbox/docker infrastructure signature), the
            # gate did NOT run to a spec-determined result — do NOT persist
            # a spec fingerprint, so the next resume re-implements instead
            # of hitting a false "spec unchanged" re-block.
            from ...agents.testing import diag_is_transient

            escalate_transient = diag_is_transient(diag)
            cls._finalize(
                ctx,
                ticket,
                repo_dir,
                branch,
                summary,
                ok=False,
                reference_files=ref_files,
                extra_roots=extra_roots,
                transient=escalate_transient,
            )
            note = (
                f"tests still failing after {max_iters} fix "
                "attempt(s) — resumable (move to READY)"
            )
            if escalate_transient:
                note += (
                    " [transient/environmental gate failure — no spec "
                    "fingerprint recorded; resume re-runs the attempt]"
                )
            return _SinglePassResult(
                next_action="escalate",
                outcome=Outcome(State.BLOCKED, note),
            )

        # retry → feed the diagnosis into the next edit pass.
        new_ic.feedback = diag
        return _SinglePassResult(
            next_action="retry",
            feedback=diag,
            ic=new_ic,
            new_msgs=new_msgs,
        )

    @classmethod
    def _run_smoke_gate(
        cls,
        ctx: StageContext,
        ticket: Ticket,
        repo_dir: Path,
        target: str,
        settings: Settings,
        passed: bool,
        diag: str,
    ) -> tuple[bool, str]:
        """Run the smoke-test gate when unit tests pass.

        Opt-in per-repo via ``smoke_command`` and ``smoke_paths``;
        skipped entirely when the ticket's introduced files don't
        match the repo's ``smoke_paths`` globs.

        Returns ``(passed, diag)`` unchanged when the smoke gate is
        skipped or passes; folds a smoke failure into
        ``(False, smoke_diag)``.
        """
        if not passed:
            return passed, diag
        smoke_cmd = (
            load_repo_smoke_command(repo_dir) or settings.smoke_command
        ).strip()
        if not smoke_cmd:
            return passed, diag
        from robotsix_mill.stages import implement as _facade

        changed = git_ops.introduced_files(repo_dir, target)
        smoke_paths = _facade.load_repo_smoke_paths(repo_dir)
        if not smoke_paths_match(changed, smoke_paths):
            return passed, diag
        smoke_passed, smoke_diag = _facade.run_smoke_agent(
            settings=settings,
            repo_dir=repo_dir,
            repo_config=ctx.repo_config,
        )
        # The board browser smoke writes its screenshot to
        # ``<clone>/artifacts/board.png`` (BOARD_SMOKE_SCREENSHOT,
        # relative to the sandbox cwd = the repo clone, the only
        # writable mount). The review stage reads it from the
        # workspace artifacts dir — a sibling of the clone, outside
        # the sandbox mount — so lift it out here. Absent for
        # non-board smokes / a failed render → review stays
        # text-only, unchanged.
        # MOVE (not copy) so the screenshot never lingers in
        # the clone's working tree — otherwise ``_finalize``'s
        # ``git add -A`` would stage and commit it into the
        # feature branch (``.png`` is not a binary artifact and
        # the smoke runs past the scope guardrail).
        ws = ctx.service.workspace(ticket)
        src_png = repo_dir / "artifacts" / "board.png"
        if src_png.exists():
            shutil.move(str(src_png), str(ws.artifacts_dir / "board.png"))
        if not smoke_passed:
            return False, smoke_diag
        return passed, diag

    @classmethod
    def _detect_no_change_contradiction(
        cls,
        ctx: StageContext,
        ticket: Ticket,
        repo_dir: Path,
        branch: str,
        settings: Settings,
        summary: str,
        spec_text: str,
        ref_files: list[str] | None,
        new_msgs: bytes | None,
        no_change_needed: bool,
        no_change_rationale: str,
        resuming: bool,
        target: str,
        extra_roots: list[Path] | None,
        attempt: int = 1,
        max_iters: int = 1,
        new_ic: _ImplementContext | None = None,
    ) -> _SinglePassResult | None:
        return _run_no_change_contradiction_check(
            cls,
            ctx,
            ticket,
            repo_dir,
            branch,
            settings,
            summary,
            spec_text,
            ref_files,
            new_msgs,
            no_change_needed,
            no_change_rationale,
            resuming,
            target,
            extra_roots,
            short_circuit_verify=short_circuit_verify,
            git_ops=git_ops,
            target_branch_for=target_branch_for,
            attempt=attempt,
            max_iters=max_iters,
            new_ic=new_ic,
        )

    @classmethod
    def _run_single_implement_pass(
        cls,
        ctx: StageContext,
        ticket: Ticket,
        repo_dir: Path,
        branch: str,
        settings,
        ic: _ImplementContext,
        attempt: int,
        max_iters: int,
        resume_history: list[Any] | None,
        resuming: bool,
        extra_roots: list[Path] | None = None,
    ) -> _SinglePassResult:
        """Run one iteration of the fix loop: agent → guardrail → test gate."""
        ws = ctx.service.workspace(ticket)
        memory_board_id = cls._memory_board_id(ctx, ticket)

        language_instructions = cls._resolve_language_instructions(
            ctx,
            ticket,
            settings,
        )
        target = target_branch_for(settings, ctx.repo_config)
        agent_level = cls._select_agent_level(ic, settings, repo_dir, target)

        # Trivial config-only additions bypass the LLM coordinator entirely.
        if agent_level == -2:
            return cls._handle_trivial_config_change(
                ctx,
                ticket,
                repo_dir,
                branch,
                settings,
                ic,
                target,
                extra_roots,
            )

        # Rename-only changes bypass the LLM coordinator entirely.
        if agent_level == 0:
            return cls._handle_rename_only_change(
                ctx,
                ticket,
                repo_dir,
                branch,
                settings,
                ic,
                target,
                extra_roots,
            )

        # Spec-exact-code tickets bypass the LLM coordinator entirely.
        if agent_level == -1:
            return cls._handle_spec_exact_edits(
                ctx,
                ticket,
                repo_dir,
                branch,
                settings,
                ic,
                target,
                extra_roots,
            )

        head_before = git_ops.head_sha(repo_dir)

        # Count this LLM implement attempt and time the agent pass.  Aggregated
        # across attempts under the same phase key (see the accumulator).
        bump_phase_counter("passes")
        with trace_phase("agent_pass"):
            agent_result = cls._invoke_implement_agent(
                ctx,
                ticket,
                repo_dir,
                branch,
                settings,
                ic,
                language_instructions,
                agent_level,
                resume_history,
                extra_roots,
                memory_board_id,
                ws,
                target_branch=target,
            )
        if agent_result.failure is not None:
            return agent_result.failure
        success = agent_result.success
        if success is None:
            raise RuntimeError("implement agent returned neither success nor failure")
        (
            summary,
            ref_files,
            updated_memory,
            conv_state,
            new_msgs,
            no_change_needed,
            no_change_rationale,
        ) = success[:7]
        # Optional 8th element: spec items the agent knowingly deferred.
        deferred_spec_items: list[str] = list(success[7]) if len(success) > 7 else []
        # Optional 9th element: verification steps the sandbox cannot run.
        deferred_verification_items: list[str] = (
            list(success[8]) if len(success) > 8 else []
        )

        pause = cls._maybe_handle_pause(
            ctx,
            ticket,
            repo_dir,
            branch,
            ws,
            summary,
            ref_files,
            conv_state,
            new_msgs,
            extra_roots,
        )
        if pause is not None:
            return pause

        updated_ref_files, updated_prev_summary = cls._persist_pass_artifacts(
            ws,
            ticket,
            ic,
            summary,
            ref_files,
            updated_memory,
            settings,
            memory_board_id,
        )

        # --- post-summary verification gate ---
        # The LLM's free-text summary can claim artifacts that never landed
        # on disk.
        # Verify those claims before accepting the pass; on failure re-prompt
        # once with a specific diagnosis instead of advancing with a false
        # summary.
        verification_result = cls._run_summary_verification(
            ticket=ticket,
            repo_dir=repo_dir,
            summary=summary,
            ic=ic,
            updated_ref_files=updated_ref_files,
            updated_prev_summary=updated_prev_summary,
            new_msgs=new_msgs,
            target_branch=target,
        )
        if verification_result is not None:
            return verification_result

        deferred_result = cls._run_deferred_spec_gate(
            ticket=ticket,
            deferred_spec_items=deferred_spec_items,
            ic=ic,
            updated_ref_files=updated_ref_files,
            updated_prev_summary=updated_prev_summary,
            new_msgs=new_msgs,
            deferred_verification_items=deferred_verification_items,
            artifacts_dir=ws.artifacts_dir,
        )
        if deferred_result is not None:
            return deferred_result

        guardrail = cls._run_scope_guardrail(
            ctx,
            ticket,
            repo_dir,
            branch,
            summary,
            ref_files,
            ic.file_map,
            settings,
            ic.spec,
            ic.feedback,
        )
        if guardrail.action == "return":
            return _SinglePassResult(
                next_action="return",
                outcome=guardrail.outcome,
            )

        new_file_map = (
            guardrail.file_map if guardrail.file_map is not None else ic.file_map
        )
        new_feedback = (
            guardrail.feedback
            if guardrail.action in ("continue", "skip_iteration")
            else ic.feedback
        )
        new_ic = _ImplementContext(
            spec=ic.spec,
            memory_text=ic.memory_text,
            reference_files=updated_ref_files,
            file_map=new_file_map,
            feedback=new_feedback,
            previous_attempt_summary=updated_prev_summary,
            open_thread_ids=ic.open_thread_ids,
        )
        if guardrail.action == "continue":
            return _SinglePassResult(
                next_action="retry",
                feedback=None,
                ic=new_ic,
                new_msgs=new_msgs,
            )

        # --- post-move stale-reference sweep: a pass that moved files must
        # not leave references to their old paths / module names anywhere
        # in the tree (no-op when nothing was renamed).
        stale_result = run_stale_path_gate(ticket, repo_dir, target, new_ic, new_msgs)
        if stale_result is not None:
            return stale_result

        # guardrail.action == "skip_iteration" — fall through to test gate.
        return cls._evaluate_test_results(
            ctx,
            ticket,
            repo_dir,
            branch,
            settings,
            ic,
            new_ic,
            summary,
            ref_files,
            new_msgs,
            no_change_needed,
            no_change_rationale,
            resuming,
            attempt,
            max_iters,
            extra_roots,
            head_before=head_before,
        )

    # ------------------------------------------------------------------
    # prerequisite gate
    # ------------------------------------------------------------------
