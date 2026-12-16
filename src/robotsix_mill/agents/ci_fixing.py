"""CI-fix agent: auto-fixes failing remote CI checks on a PR branch.

Reads the failing check-run summary/details from the forge, inspects
the affected files in the ticket's workspace clone, makes the minimal
code change to fix the failure, runs the project's local tests, and
commits.

The agent now DRIVES the full push flow via bridged git tools
(``git_fetch``, ``git_remote_sha``, ``git_push_with_lease``,
``git_branch_ancestry``) that the mill executes host-side with
the per-repo token — the agent stays network-isolated and never
sees credentials.  On a lease rejection the agent inspects the
remote ancestry and auto-recovers when the remote only carries
its own prior push (no foreign commits).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from ..config import Settings, get_secrets
from .prompt_blocks import section


class CiFixResult(BaseModel):
    """Structured output from the CI-fix agent."""

    status: Literal["DONE", "FAILED", "OUT_OF_SCOPE", "TOOLCHAIN_MISSING"]
    summary: str
    updated_memory: str = ""
    pattern_category: str = ""
    pattern_signature: str = ""
    pattern_approach: str = ""
    out_of_scope_reason: str = ""
    failing_check: str = ""  # populated for DONE (check(s) fixed) and OUT_OF_SCOPE
    required_change_area: str = ""
    # Populated for TOOLCHAIN_MISSING: the absent binary (e.g. "flutter" /
    # "dart") and the stable mill-infra gap id used for dedup
    # (ci_fix_missing_dart_toolchain).
    toolchain: str = ""
    gap_id: str = ""


def _apply_ci_fix_checkpoint(
    tools: list[Any],
    checkpoint: Any | None,
    resume_history: list[Any] | None,
    repo_dir: Path,
    *,
    request_limit: int,
) -> tuple[list[Any], dict[str, Any]]:
    """Wire budget-cap checkpointing into the ci_fix agent run.

    Wraps every tool so completed steps are persisted and the pass is
    stopped (checkpoint finalized) a few tool calls before the coordinator
    tool-call cap — a resume then continues from the last completed step
    instead of re-exhausting the cap.  The wrapper is the same duck-typed
    helper the implement coordinator uses.  On resume, the prior pass's
    compact history is seeded via ``message_history`` so the agent does not
    restart from scratch.

    Returns the (possibly wrapped) tool list and the ``run_kwargs`` dict for
    ``load_and_run_agent``.
    """
    from pydantic_ai.usage import UsageLimits

    if checkpoint is not None and getattr(checkpoint, "enabled", False):
        from .coordinating import _wrap_tools_with_checkpoint

        tools = _wrap_tools_with_checkpoint(tools, checkpoint, repo_dir)

    run_kwargs: dict[str, Any] = {
        "usage_limits": UsageLimits(request_limit=request_limit)
    }
    if resume_history:
        run_kwargs["message_history"] = resume_history
    return tools, run_kwargs


def run_ci_fix_agent(
    *,
    settings: Settings,
    repo_dir: Path,
    branch: str,
    failing_summary: str,
    memory: str = "",
    previous_attempts: str = "",
    ticket_id: str = "",
    board_id: str = "",
    target: str = "main",
    remote_url: str | None = None,
    token: str | None = None,
    token_provider: Callable[[], str | None] | None = None,
    token_cache_clear: Callable[[], None] | None = None,
    ci_log_fetch_fn: Callable[[int, bool], str] | None = None,
    sandbox_image: str | None = None,
    checkpoint: Any | None = None,
    resume_history: list[Any] | None = None,
) -> CiFixResult:
    """Run the CI-fix agent, which OWNS the fix→push→verify loop.

    Uses the LLM (pydantic-ai agent) with sandboxed file + shell tools
    scoped to *repo_dir*, plus bridged git tools that execute host-side
    with *remote_url* and *token* so the agent can drive fetch + push.

    The agent is ONE-SHOT: it fixes the failure, pushes, and reports DONE.
    It does NOT wait for CI verification — the orchestrator re-checks CI on
    the next poll cycle.  If CI is still failing, the agent will be
    re-invoked with the new failure summary.

    When *ci_log_fetch_fn* is provided, the agent also gets the
    ``fetch_ci_logs`` tool: it can fetch the logs for any workflow run by
    run id or URL, with an option for full (uncapped) logs.  *ci_log_fetch_fn*
    is the host-side forge probe returning log text for a given run id and
    *full_log* flag.

    Returns a ``CiFixResult`` with status, summary, and updated memory.

    This is the mockable seam — tests monkeypatch it to avoid real LLM
    and Docker calls.
    """
    if not get_secrets().openrouter_api_key:
        raise RuntimeError("OPENROUTER_API_KEY is not set")

    # --- load structured pattern memory ---
    from .ci_patterns import (
        CiPatternEntry,
        find_relevant_patterns,
        load_patterns,
        save_patterns,
    )
    from .fs_tools import build_fs_tools
    from .yaml_loader import load_and_run_agent

    patterns_file = settings.ci_patterns_file_for(board_id)
    patterns = load_patterns(patterns_file)
    relevant = find_relevant_patterns(patterns, failing_summary, limit=3)

    if relevant:
        lines: list[str] = []
        for p in relevant:
            verdict = "SUCCESS" if p.success else "FAILED"
            lines.append(
                f"- [{verdict}, {p.attempts} attempt(s)] {p.category}: "
                f'"{p.signature}" → {p.approach} (ticket {p.ticket_id})'
            )
        patterns_text = "\n".join(lines)
    else:
        patterns_text = "(no prior patterns for this failure)"

    # Build sandboxed fs tools confined to the ticket's own clone.
    tools = build_fs_tools(Path(repo_dir), settings, sandbox_image=sandbox_image)

    # Build bridged git tools (host-side, with per-repo token) so the
    # agent can drive fetch + push without ever seeing credentials.
    # Always built — when remote_url is empty (e.g. tests), the tools
    # return clear errors rather than failing silently.
    from .bridged_git_tools import build_bridged_git_tools

    tools.extend(
        build_bridged_git_tools(
            repo_dir=Path(repo_dir),
            branch=branch,
            target=target,
            remote_url=remote_url or "",
            token=token,
            token_provider=token_provider,
            token_cache_clear=token_cache_clear,
        )
    )

    # Give the agent a tool to fetch CI logs on demand — the failure summary
    # includes truncated logs, but the agent may need the full log for a
    # specific run or a run the summary didn't include.  The tool is always
    # wired so the prompt's call directive resolves; when ci_log_fetch_fn is
    # None (multi-repo merge path / tests) it returns
    # CI_LOG_FETCH_UNAVAILABLE.
    from .ci_log_fetch_tool import build_ci_log_fetch_tool

    tools.append(
        build_ci_log_fetch_tool(
            branch=branch,
            fetch_fn=ci_log_fetch_fn,
        )
    )

    user_prompt_parts = [
        f"CI is failing on branch '{branch}' in {repo_dir}. "
        + "Here is the failing check summary:\n\n"
        + f"```\n{failing_summary}\n```",
    ]
    if patterns_text != "(no prior patterns for this failure)":
        user_prompt_parts.append(
            "## Prior fix attempts for similar failures\n\n" + patterns_text
        )
    if previous_attempts:
        user_prompt_parts.append(
            "## Previous attempts on this ticket\n\n"
            "The following is a compacted history of prior ci-fix attempts "
            "on this ticket.  Use it to avoid repeating approaches that "
            "already failed.\n\n" + previous_attempts
        )
    if memory:
        user_prompt_parts.append(section("memory", memory))
    user_prompt_parts.append("Follow the system prompt exactly.")
    user_prompt = "\n\n".join(user_prompt_parts)

    # Budget-cap checkpointing: wrap the tools and seed resume history so a
    # capped pass can continue from its last completed step (see
    # ``_apply_ci_fix_checkpoint``).
    tools, run_kwargs = _apply_ci_fix_checkpoint(
        tools,
        checkpoint,
        resume_history,
        Path(repo_dir),
        request_limit=settings.ci_fix_request_limit,
    )

    result = load_and_run_agent(
        settings=settings,
        definition_name="ci_fix",
        tools=tools,
        prompt=user_prompt,
        what="ci_fix",
        repo_dir=Path(repo_dir),
        board_id=board_id,
        system_prompt_format_kwargs={
            "repo_dir": repo_dir,
            "branch": branch,
            "target": target,
        },
        run_kwargs=run_kwargs,
    )

    # --- persist structured pattern entry ---
    output = result.output
    # An OUT_OF_SCOPE verdict is not a fix-attempt pattern — skip persistence.
    if output.pattern_signature and output.status != "OUT_OF_SCOPE":
        from datetime import datetime

        entry = CiPatternEntry(
            category=output.pattern_category or "unknown",
            signature=output.pattern_signature,
            approach=output.pattern_approach or "unknown",
            success=(output.status == "DONE"),
            attempts=1,
            ticket_id=ticket_id or "unknown",
            timestamp=datetime.now(UTC).isoformat(),
        )
        patterns.append(entry)
        try:
            save_patterns(patterns_file, patterns)
        except Exception:
            import logging

            logging.getLogger(__name__).warning(
                "ci_fix: failed to save patterns to %s",
                patterns_file,
                exc_info=True,
            )

    import opentelemetry.trace

    try:
        opentelemetry.trace.get_tracer_provider().force_flush(timeout_millis=5000)  # type: ignore[attr-defined]
    except Exception:
        import logging

        logging.getLogger(__name__).debug("ci_fix: force_flush failed", exc_info=True)
    return output
