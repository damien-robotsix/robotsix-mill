"""Generic LLM runner for bespoke per-repo periodic agents.

A bespoke agent is operator-authored YAML committed to a managed
repo's source tree at ``<repo>/.robotsix-mill/agents/<name>.yaml``.
The YAML carries the entire prompt; everything else (tool palette,
output shape, retry/usage limits, memory plumbing) is fixed in code
so a managed repo can not turn arbitrary execution loose on mill.

Tool palette: ``explore``, ``read_file``, ``list_dir``, and
``web_research`` (when ``web=true`` on the YAML). No write/edit/run
tools. Drafts are emitted via structured output, not by a separate
ticket-emission tool — keeps the agent loop short and the contract
inspectable from outside.
"""

from __future__ import annotations

import contextlib
import logging
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ..config import Settings
from .bespoke_loader import BespokeAgentDefinition

log = logging.getLogger("robotsix_mill.bespoke")

# Mirrors the ``MAX_GAPS`` cap in ``auditing.py``: bespoke agents are
# narrow checkers; a pass that wants to emit ten things on one cycle
# almost always means the prompt is too broad. Cap and let the next
# cycle pick up the rest.
MAX_DRAFTS = 5


class BespokeResult(BaseModel):
    """Structured output from one bespoke pass.

    Shape intentionally mirrors :class:`~.auditing.AuditResult` so the
    shared :func:`~..pass_runner.run_agent_pass` boilerplate (memory
    persist + draft-ticket creation + dedup) accepts it without
    branching.

    Prompt contract: ``draft_titles`` / ``draft_bodies`` are parallel
    lists, one entry per draft. By default every draft lands on the
    host repo's board. An audit that inspects *other* fleet repos must
    also set ``draft_repo_ids`` (parallel list, one registered repo_id
    per draft, ``""`` for the host board) so each draft is filed on the
    audited repo's board; the runner stamps such drafts with
    ``Audited from: <host repo> / <agent name>``.
    """

    updated_memory: str = ""
    draft_titles: list[str] = Field(default_factory=list)
    draft_bodies: list[str] = Field(default_factory=list)
    gap_ids: list[str] = Field(default_factory=list)
    draft_repo_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Optional, one entry per draft (parallels draft_titles/"
            "draft_bodies). Empty string or missing entry files the draft "
            "on the host repo's board. A registered repo_id (e.g. "
            "'robotsix-mill') files it on that repo's board instead — set "
            "it when auditing another repo. Unknown ids fall back to the "
            "host board."
        ),
    )


def run_bespoke_agent(
    *,
    settings: Settings,
    definition: BespokeAgentDefinition,
    memory: str = "",
    recent_proposals: str = "",
    verified_proposals: str = "",
    repo_dir: Path | None = None,
) -> BespokeResult:
    """Execute one bespoke-agent pass.

    Builds a pydantic-ai agent with:

    - the operator-authored ``definition.system_prompt`` as the entire
      system prompt (no shipped YAML merged in);
    - a read-only tool palette derived from *repo_dir* — ``explore``,
      ``read_file``, ``list_dir``, and (when ``definition.web`` is
      True) ``web_research``;
    - structured output of type :class:`BespokeResult`.

    Bespoke agents never get ``write_file``, ``edit_file``, or
    ``run_command`` — those would let any managed-repo committer turn
    mill into a mutation engine. Drafts are emitted via the structured
    output and surfaced to the operator as DRAFT tickets on the repo's
    board.
    """
    from pydantic_ai import PromptedOutput
    from pydantic_ai.usage import UsageLimits

    from ._repo_tools import _build_repo_tools
    from .base import _safe_close, build_agent
    from .prompt_blocks import section
    from .retry import run_agent

    tools = _build_repo_tools(repo_dir, settings, tool_names=("read_file", "list_dir"))

    def _build() -> Any:
        return build_agent(
            settings,
            name=f"bespoke:{definition.name}",
            system_prompt=definition.system_prompt,
            level=definition.level,
            tools=tools,
            web_knowledge=definition.web_knowledge,
            report_issue=False,
            read_ticket=False,
            reply_to_thread=False,
            close_thread=False,
            list_threads=False,
            ask_user=False,
            output_type=PromptedOutput(BespokeResult),
            retries=2,
            skills=[],
            repo_dir=repo_dir,  # confine SDK built-in edits to the workspace clone
        )

    agent = _build()

    # Remember how to rebuild this agent on the FALLBACK provider slot (same
    # capability level) so :func:`~robotsix_mill.agents.retry.run_agent` can
    # switch providers when the default one is unavailable — a dead Claude CLI
    # credential (ClaudeSDKAuthError) or an exhausted subscription. This
    # mirrors ``build_agent_from_definition``: the rebuild re-invokes
    # ``build_agent`` with ``slot=None``, which resolves the slot the failover
    # tracker designates as active (the caller arms ``fallback`` before
    # invoking the hook). Opt-in: the fallback slot is keyed OpenRouter (paid
    # per token), so by default the auth/exhaustion propagates and the pass
    # errors out — operators flip ``provider_failover_enabled`` to opt in.
    if settings.provider_failover_enabled:
        with contextlib.suppress(AttributeError, TypeError):
            agent._failover_rebuild = _build

    forge_url = settings.forge_remote_url or "(not configured)"
    verified_block = ("\n\n" + verified_proposals) if verified_proposals else ""
    prompt = (
        f"{recent_proposals}"
        + verified_block
        + "\n\n"
        + section("forge-remote-url", forge_url)
        + "\n\n"
        + section("memory", memory or "(empty — start a new ledger)")
        + "\n\n"
        + "Perform the inspection and return your result."
    )

    # A per-agent ``request_limit`` on the definition overrides the global
    # ``bespoke_request_limit`` setting, so one heavy checker (e.g.
    # component-security-audit) can declare a bounded budget in its own
    # YAML without inflating every bespoke agent's default. None (the
    # common case) falls back to the shared setting.
    limits = UsageLimits(
        request_limit=definition.request_limit or settings.bespoke_request_limit
    )
    try:
        result = run_agent(
            agent,
            lambda h: h.run_sync(prompt, usage_limits=limits),
            what=f"bespoke:{definition.name}",
        )
    finally:
        _safe_close(agent)
    out = result.output
    out.draft_titles = out.draft_titles[:MAX_DRAFTS]
    out.draft_bodies = out.draft_bodies[:MAX_DRAFTS]
    out.gap_ids = out.gap_ids[:MAX_DRAFTS]
    out.draft_repo_ids = out.draft_repo_ids[:MAX_DRAFTS]
    return out
