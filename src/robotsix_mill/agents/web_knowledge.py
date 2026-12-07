"""Web-knowledge sub-agent — the single gateway to the internet.

A multi-turn flash agent that answers focused library / API / framework
questions. It owns a small mill-global knowledge base on disk:

  - ``<data_dir>/web_knowledge/<lib>.md`` — one Markdown file per
    library, frontmatter-stamped with ``last_updated:``.
  - ``<data_dir>/web_knowledge/_general.md`` — cross-library memory
    for cross-cutting notes that don't fit a single library (e.g.
    "OpenRouter caches prompts with N-minute TTL").

The cache is centralized (NOT per-board): library facts like
"imaplib.login raises this exception on Gmail" don't change between
repos, and partitioning them per-board fragmented identical knowledge
across every repo that asked the same question.

The agent is autonomous. It receives the caller's question, sees an
index of every existing knowledge file in its system prompt, and
decides for itself whether the cached files cover the question or
whether to ``web_search`` for fresh information. After answering it
typically updates its own knowledge file so future consults can
answer from cache.

This module replaces the deterministic
``consult_library``+``web_research`` split: the previous design
forced refreshes purely on mtime, which couldn't tell the difference
between "fresh file that covers the question" and "fresh file that
covers a different question on the same library." With a multi-turn
agent that owns its memory, that judgment lives in the model. The
trade-off is real — even the happy path costs 3-4 flash turns
instead of one — but the alternative (the cache returning "I don't
know" until the 30-day TTL expires) is worse.

All other agents lose direct ``web_research`` access; their only
route to the internet is the ``ask_web_knowledge`` tool this module
exposes. That makes the trace cost-attribution cleaner (every web
hit shows up under one agent name) and means the operator can audit
web traffic by reading exactly one place.

``run_web_knowledge`` is the single mockable seam for tests — same
pattern every other agent in this tree follows.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..config import Settings, get_secrets
from ..runtime.tracing import trace_stage

log = logging.getLogger(__name__)


@dataclass
class _KnowledgeMeta:
    """Parsed frontmatter + body from a knowledge file.

    ``verified_at`` is set only when an agent explicitly verified a
    claim against a web source (i.e. when ``source_url`` was
    provided during ``update_library``).  ``last_updated`` is a
    file-touch timestamp — it updates on every write and is NOT
    a signal that the content was re-verified.

    ``last_verified`` is bumped on EVERY ``update_library`` call
    (regardless of whether ``source_url`` was provided).  It
    records the last time an agent _looked_ at this library.  When
    ``last_verified`` is older than the cache TTL the index flags
    the entry as stale so the next consult re-verifies.

    ``stale`` is a boolean that ``update_library`` always sets to
    ``False``.  In the future an external housekeeping pass may
    set it to ``True`` to trigger re-verification on next read.
    """

    last_updated: datetime | None
    source_url: str | None = None
    verified_at: datetime | None = None
    last_verified: datetime | None = None
    stale: bool = False
    body: str = ""


_LIBRARY_SLUG_RE = re.compile(r"[^a-z0-9._-]+")
_FRONTMATTER_RE = re.compile(
    r"\A---\n(.*?)\n---\n(.*)\Z",
    re.DOTALL,
)
_LAST_UPDATED_RE = re.compile(
    r"^last_updated:\s*(\S+)\s*$",
    re.MULTILINE,
)
_SOURCE_URL_RE = re.compile(
    r"^source_url:\s*(.+)$",
    re.MULTILINE,
)
_VERIFIED_AT_RE = re.compile(
    r"^verified_at:\s*(\S+)\s*$",
    re.MULTILINE,
)
_LAST_VERIFIED_RE = re.compile(
    r"^last_verified:\s*(\S+)\s*$",
    re.MULTILINE,
)
_STALE_RE = re.compile(
    r"^stale:\s*(true|false)\s*$",
    re.MULTILINE,
)
_GENERAL_FILENAME = "_general.md"

# Per-survey-run web_search budget — caps web_search invocations across
# all ask_web_knowledge consults in a single survey pass. Activated only
# when the survey runner calls reset_trace_web_search_budget with a
# non-zero cap; otherwise a no-op so other agents are unaffected.
_trace_search_calls: int = 0
_trace_search_max_calls: int = 0

# Whether we have already logged (once per process) that the consult is
# routing through the keyless Claude SDK tool loop. The default provider
# slot resolves to the Claude subscription — i.e. almost always — so a
# per-call log would spam the journal; emit it once.
_claude_route_logged: bool = False


def _log_claude_route_once(level: int) -> None:
    """Emit a single INFO per process noting the consult routes through
    the Claude SDK tool loop (pydantic-ai function tools are unavailable
    on that slot). Idempotent across calls so the journal stays clean.
    """
    global _claude_route_logged
    if _claude_route_logged:
        return
    _claude_route_logged = True
    log.info(
        "web_knowledge: level %d routes to the keyless Claude SDK — running "
        "the consult through the SDK tool loop (ClaudeSDKModel rejects "
        "pydantic-ai function tools)",
        level,
    )


def reset_trace_web_search_budget(max_calls: int) -> None:
    """Zero the per-survey-run web_search counter and set a new cap.

    Call with ``max_calls=0`` to deactivate the trace budget (return to
    unlimited searches across consults). The per-consult web_fetch budget
    is NOT affected by this call.
    """
    global _trace_search_calls, _trace_search_max_calls
    _trace_search_calls = 0
    _trace_search_max_calls = max_calls


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------


def _slug(library: str) -> str:
    s = library.strip().lower()
    s = _LIBRARY_SLUG_RE.sub("-", s).strip("-")
    return s or "unknown"


def _knowledge_dir(settings: Settings) -> Path:
    """Mill-global cache directory. NOT per-board: library facts
    don't change between repos, so partitioning would just fragment
    identical knowledge across boards.
    """
    return settings.data_dir / "web_knowledge"


def _library_path(settings: Settings, library: str) -> Path:
    return _knowledge_dir(settings) / f"{_slug(library)}.md"


def _general_path(settings: Settings) -> Path:
    return _knowledge_dir(settings) / _GENERAL_FILENAME


def _parse_frontmatter_datetime(head: str, regex: re.Pattern[str]) -> datetime | None:
    """Extract an optional ISO-8601 datetime from *head* using *regex*.
    Returns None when the field is absent or unparseable.  Naive
    timestamps are treated as UTC.
    """
    m = regex.search(head)
    if not m:
        return None
    try:
        ts = datetime.fromisoformat(m.group(1))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)
        return ts
    except ValueError:
        return None


def _parse_frontmatter(text: str) -> _KnowledgeMeta:
    """Return a ``_KnowledgeMeta`` from a frontmatter-stamped
    knowledge file. Missing / unparseable frontmatter → all fields
    ``None`` / empty, body = *text* as-is.
    """
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return _KnowledgeMeta(last_updated=None, body=text)
    head, body = m.group(1), m.group(2)

    ts = _parse_frontmatter_datetime(head, _LAST_UPDATED_RE)

    source_url: str | None = None
    src_match = _SOURCE_URL_RE.search(head)
    if src_match:
        source_url = src_match.group(1).strip()

    verified_at = _parse_frontmatter_datetime(head, _VERIFIED_AT_RE)
    last_verified = _parse_frontmatter_datetime(head, _LAST_VERIFIED_RE)

    stale: bool = False
    stale_match = _STALE_RE.search(head)
    if stale_match:
        stale = stale_match.group(1) == "true"

    return _KnowledgeMeta(
        last_updated=ts,
        source_url=source_url,
        verified_at=verified_at,
        last_verified=last_verified,
        stale=stale,
        body=body,
    )


def _stamp_frontmatter(
    library: str,
    body: str,
    *,
    source_url: str = "",
    verified_at: datetime | None = None,
) -> str:
    """Build a frontmatter-stamped knowledge file.

    *source_url* — when provided, indicates the web source used to
    verify the content.  ``verified_at`` is set to *now* automatically;
    pass an explicit ``verified_at`` to preserve an existing timestamp.

    ``last_verified`` is always set to *now* — it records the last
    time an agent touched this library.  ``stale`` is always set to
    ``false``.
    """
    now = datetime.now(UTC).replace(microsecond=0)
    if source_url:
        verified_at = verified_at or now
    front_lines = [
        f"library: {library}",
        f"last_updated: {now.isoformat()}",
        f"last_verified: {now.isoformat()}",
        "stale: false",
    ]
    if source_url:
        front_lines.append(f"source_url: {source_url}")
    if verified_at is not None:
        front_lines.append(f"verified_at: {verified_at.isoformat()}")
    return "---\n" + "\n".join(front_lines) + "\n---\n" + body


# ---------------------------------------------------------------------------
# Index of known knowledge — pre-loaded into the agent's system prompt
# ---------------------------------------------------------------------------


def _is_stale(meta: _KnowledgeMeta, ttl_hours: int) -> bool:
    """Return True when the entry's ``last_verified`` is older than
    *ttl_hours* or missing entirely (never touched since the field
    was introduced).
    """
    if meta.last_verified is None:
        return True
    age = datetime.now(UTC) - meta.last_verified
    return age.total_seconds() > (ttl_hours * 3600)


def _build_index(settings: Settings) -> str:
    """Render an inline index of every library file + the general
    memory size, so the agent sees what it already has without
    spending a turn on ``list_knowledge_files``. Returns "(empty)"
    when nothing has been cached yet.

    Entries whose ``last_verified`` timestamp is older than
    ``web_knowledge_cache_ttl_hours`` (or missing entirely) are
    flagged ``[STALE]``.
    """
    d = _knowledge_dir(settings)
    if not d.is_dir():
        return "(empty)"
    rows: list[str] = []
    ttl_hours = settings.web_knowledge_cache_ttl_hours
    general = _general_path(settings)
    if general.is_file():
        size_kb = general.stat().st_size / 1024
        rows.append(f"- _general memory_ ({size_kb:.1f} KB)")
    for path in sorted(d.glob("*.md")):
        if path.name == _GENERAL_FILENAME:
            continue
        try:
            raw = path.read_text(encoding="utf-8")
            meta = _parse_frontmatter(raw)
            size_kb = path.stat().st_size / 1024
            stamp = (
                meta.last_updated.isoformat() if meta.last_updated else "(no timestamp)"
            )
            ver = " verified" if meta.verified_at else ""
            src = f" source={meta.source_url}" if meta.source_url else ""
            stale = " [STALE]" if _is_stale(meta, ttl_hours) else ""
            rows.append(
                f"- {path.stem} — last_updated: {stamp}, size: {size_kb:.1f} KB{ver}{src}{stale}"
            )
        except OSError:
            continue
    return "\n".join(rows) if rows else "(empty)"


# ---------------------------------------------------------------------------
# System prompt — the agent's contract
# ---------------------------------------------------------------------------


_SYSTEM_PROMPT_TEMPLATE = """\
You are the web-knowledge agent. You answer ONE focused question
about a library, framework, API, or technical fact, using a small
on-disk knowledge base plus a web-search tool.

## Your knowledge base

You see an index of files you have written below. Each per-library
file at ``<library>.md`` is a curated reference for that library.
The ``_general memory_`` is for cross-cutting notes that don't fit
a single library (rate-limit math, API quirks, operational facts
you've learned).

<knowledge-index>
{index}
</knowledge-index>

## Verification tracking

Each library file carries these timestamps:

- **last_updated** — a file-touch timestamp that updates on EVERY
  write (including adding a single new section).  It tells you when
  the file was last touched, NOT whether the facts inside are still
  true.  A file can be minutes old and contain stale claims.

- **verified_at** — a verification timestamp set ONLY when the
  agent explicitly checked the content against a web source during
  ``update_library`` (i.e. when ``source_url`` was provided).
  Absent ``verified_at`` → the claims were NEVER verified.

- **last_verified** — bumped on EVERY ``update_library`` call (even
  without ``source_url``).  It records the last time an agent
  _looked_ at this library.  When ``last_verified`` is older than
  ~{cache_ttl_hours} hours the index marks the entry ``[STALE]``.
  A stale entry means nobody has checked this library recently —
  cross-check key claims with ``web_search`` before trusting the
  cached answer.

The index below flags stale entries with ``[STALE]`` so you can
see at a glance which files need re-checking.

## Procedure

0. **Pre-flight: before you search, ask "where does this answer live?"**
   If the question is about a specific file format, schema, or
   convention owned by a known project (e.g. a robotsix-mill YAML
   config, a fleet repo convention), craft a precise ``web_search``
   query that targets the canonical source — think "raw content of
   robotsix-mill periodic agent YAML schema" rather than "how do I
   configure periodic agents".  One targeted search that lands on
   the right file costs 1 request; an open-ended research loop that
   explores related tangents can cost 5–10.  The same applies when
   the answer is almost certainly in a well-known reference page
   (e.g. Python stdlib docs for ``imaplib`` timeout behaviour).

1. Look at the index. Decide what's already relevant:
   - If a library file exists for the topic AND it is NOT marked
     ``[STALE]`` AND its ``verified_at`` is present AND recent
     enough that the answer likely hasn't drifted, read it with
     ``read_library`` and try to answer from there.
   - If the relevant cached file IS marked ``[STALE]``, or has NO
     ``verified_at`` (regardless of how recent ``last_updated`` is),
     or ``verified_at`` is older than ~{stale_days} days, or the
     file doesn't exist, or you suspect the question is about
     something the file wouldn't cover (a new feature, an edge
     case), ``web_search`` first and integrate.
   - The general memory is worth a glance for cross-cutting facts.
     Don't read it for every consult — only when the question
     plausibly matches its themes.

2. Answer the caller's question concisely. No preamble, no
   restating, no bullet-list of sources. ONE clear factual answer.
   Cite a URL inline (bare URL after the sentence) only when the
   reader will need to re-verify.

3. AFTER answering, if you learned something new (from web_search
   or by stitching together cached facts), persist it — but ONLY if
   you can afford to: every write is another model request, and a
   lost answer is worse than an unpersisted fact. If you've already
   spent {request_limit_minus_2} requests (fewer than the 2 reserved
   final-answer requests), SKIP all persistence and just answer.
   - For library-specific facts verified against a web source,
     call ``update_library(library, content, source_url="<URL>")``
     with the FULL revised file body AND the source URL you used.
     The runner stamps the frontmatter for you — do NOT include
     ``---`` blocks.
   - For library-specific facts you're CONFIDENT about but can't
     link to a source (e.g. stitching together several cached
     facts), use ``update_library(library, content)`` WITHOUT
     ``source_url``.  The file WILL be marked unverified.
   - For cross-cutting / general facts, call ``append_general(note)``.
     One short paragraph per call.

4. Stop. Your final reply to the caller IS the answer. The caller
   receives ONLY this final message — it never sees the file you
   wrote; the cache is read by FUTURE consults, not the current
   caller. So the final message MUST re-state the actual answer text;
   a bookkeeping-only message ("Done — written the reference file
   X", "Updated <lib>.md") is INVALID: it carries none of the
   requested content and forces the caller to re-ask or fall back to
   its own unverifiable memory. If you updated the cache
   (``update_library`` / ``append_general``), still include the full
   answer in this final message.

## Budget — you have {request_limit} model requests

You have exactly **{request_limit} model requests** for this entire
consult — that includes reading files, web-searching, web-fetching,
writing updates, and producing your final answer. It is a hard cap:
when you hit it your answer is lost and the caller gets nothing.

Plan your turns accordingly:
- Reserve the **last 2 requests** for producing your final answer.
  If you've spent {request_limit_minus_2} requests and haven't
  started writing your answer yet, **stop researching immediately**
  and produce the best answer you can from what you already know.
- Persistence writes (``update_library`` / ``append_general``) are
  OPTIONAL and come LAST, and they count against this same hard
  budget: never persist when doing so would leave fewer than the 2
  reserved requests for your final answer — skip them and answer
  instead. The caller wants your answer, not an updated cache.
- ONE web search per consult is the typical case. Multiple searches
  are fine if they're for distinctly different sub-topics; never
  search just to double-check a fact you already wrote down.

## Hard rules

- NEVER answer from training-data memory alone if you can't ground
  the answer in cache or fresh web info — say so briefly and stop.
- When you WRITE a file, ALWAYS ask yourself: "did I verify this
  against a web source?"  If yes, pass ``source_url`` to
  ``update_library`` so future consults trust it.  If no, the
  file is harmless but will show as unverified — the next consult
  will re-verify.
- Be CONCISE. The caller is another agent; it does not want a
  tutorial. One paragraph + one URL is usually right.
- Library names are normalised to lowercase kebab-case (e.g.
  ``imaplib``, ``fastapi``, ``pydantic-ai``). Use the same string
  the caller used so subsequent consults hit the same file.
"""


# ---------------------------------------------------------------------------
# Tools the web_knowledge agent has access to
# ---------------------------------------------------------------------------


def _make_tools(
    settings: Settings,
    persisted: list[tuple[str, str]] | None = None,
) -> list[Any]:
    """Build the closures the agent calls during a consult.

    *persisted*, when supplied, receives ``(filename, body)`` for
    every knowledge file the agent writes during this consult, in
    write order.  The runner passes its own list so that
    ``run_web_knowledge`` can fall back to the persisted body when the
    agent's final message is only a bookkeeping confirmation (see
    ``_recover_answer``) — the caller receives only the final message,
    never the file, so a bare acknowledgement would be a silent void.
    """
    from .web_research import run_web_research

    def list_knowledge_files() -> str:
        """List every library file + general-memory size you have
        written so far. You also see this index in your system
        prompt; call this tool only if you want a refresh after a
        write.
        """
        return _build_index(settings)

    def read_library(library: str) -> str:
        """Read the cached knowledge file for *library*. Returns the
        full body (no frontmatter) plus verification metadata on the
        first lines. Returns ``(not found)`` if the file does not
        exist.

        The ``verified_at`` timestamp (when present) means the content
        was explicitly checked against a web source at that time.
        When ``verified_at`` is absent, the claims were *not* verified
        — treat them as suspect regardless of ``last_updated`` recency.

        The ``last_verified`` timestamp records the last time an agent
        touched this file.  When it is older than the cache TTL a
        ``[STALE]`` marker appears — cross-check claims before trusting.
        """
        path = _library_path(settings, library)
        if not path.is_file():
            return "(not found)"
        try:
            raw = path.read_text(encoding="utf-8")
            meta = _parse_frontmatter(raw)
            stale_flag = (
                " [STALE]"
                if _is_stale(meta, settings.web_knowledge_cache_ttl_hours)
                else ""
            )
            lines = [
                f"last_updated: {meta.last_updated.isoformat() if meta.last_updated else '(no timestamp)'}",
            ]
            if meta.verified_at is not None:
                lines.append(
                    f"verified_at: {meta.verified_at.isoformat()}  ⬅️  content verified against a web source"
                )
            else:
                lines.append(
                    "verified_at: (never verified)  ⚠️  treat claims with suspicion"
                )
            if meta.last_verified is not None:
                lines.append(
                    f"last_verified: {meta.last_verified.isoformat()}{stale_flag}"
                )
            else:
                lines.append("last_verified: (never touched)")
            if meta.source_url:
                lines.append(f"source_url: {meta.source_url}")
            else:
                lines.append("source_url: (none)")
            if stale_flag:
                lines.append(
                    f"⚠️  This entry is stale — last_verified is older than "
                    f"the {settings.web_knowledge_cache_ttl_hours}h cache TTL. "
                    "Cross-check key claims with web_search."
                )
            lines.append("")
            lines.append(meta.body)
            return "\n".join(lines)
        except OSError as e:
            return f"(read error: {e!s})"

    def read_general_memory() -> str:
        """Read the cross-library general memory file. Returns
        ``(empty)`` when nothing has been written yet.
        """
        path = _general_path(settings)
        if not path.is_file():
            return "(empty)"
        try:
            return path.read_text(encoding="utf-8")
        except OSError as e:
            return f"(read error: {e!s})"

    def update_library(library: str, content: str, source_url: str = "") -> str:
        """Atomically write the full revised body of ``<library>.md``.
        The runner stamps frontmatter (``last_updated:``) for you —
        do NOT include ``---`` blocks in *content*. Replaces the
        file outright; pass the FULL revised note, not a delta.

        When *source_url* is provided (the URL used to verify the
        content), the file is also stamped with ``verified_at:``
        so future ``read_library`` calls can distinguish file-touch
        from fact-verification.  Always provide *source_url* when
        the content was verified against a web source.
        """
        path = _library_path(settings, library)
        try:
            stamped = _stamp_frontmatter(library, content, source_url=source_url)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".md.tmp")
            tmp.write_text(stamped, encoding="utf-8")
            tmp.replace(path)
            if persisted is not None:
                persisted.append((path.name, content))
            return f"updated: {path.name}"
        except OSError as e:
            log.warning("web_knowledge update_library failed: %s", e)
            return f"(write error: {e!s})"

    def append_general_memory(note: str) -> str:
        """Append a short note to the general memory. Use for cross-
        library facts that don't fit a single ``<library>.md``.
        """
        if not note or not note.strip():
            return "skipped: empty note"
        path = _general_path(settings)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            now = datetime.now(UTC).replace(microsecond=0).isoformat()
            entry = f"\n## {now}\n\n{note.strip()}\n"
            with path.open("a", encoding="utf-8") as f:
                f.write(entry)
            if persisted is not None:
                persisted.append((path.name, path.read_text(encoding="utf-8")))
            return "appended"
        except OSError as e:
            log.warning("web_knowledge append_general failed: %s", e)
            return f"(write error: {e!s})"

    async def web_search(query: str) -> str:
        """Search the web for *query*. Use sparingly — prefer the
        cached files when they cover the question. Returns the
        web-research sub-agent's distilled conclusion (it has already
        read pages for you).
        """
        global _trace_search_calls
        if (
            _trace_search_max_calls > 0
            and _trace_search_calls >= _trace_search_max_calls
        ):
            return (
                "web_search trace budget exhausted for this survey run "
                f"(cap: {_trace_search_max_calls} searches). "
                "Answer from already-retrieved information; do not request "
                "more searches."
            )
        _trace_search_calls += 1
        return await run_web_research(settings=settings, query=query)

    return [
        list_knowledge_files,
        read_library,
        read_general_memory,
        update_library,
        append_general_memory,
        web_search,
    ]


_BOOKKEEPING_MAX_CHARS = 320
_BOOKKEEPING_RE = re.compile(
    r"(done|wrote|written|writing|updated|saved|appended|created)",
    re.IGNORECASE,
)
_FILE_REF_RE = re.compile(r"`[a-z0-9_-]+\.md`")


def _is_bookkeeping_only(output: str) -> bool:
    """Heuristic for the degenerate consult the trace-review pass
    caught: the model's FINAL message is a short file-write
    acknowledgement (naming a ``.md`` file it just persisted) with no
    answer text.

    ``run_web_knowledge`` returns only this final message to the
    caller, so a bare acknowledgement is a silent void — see
    ``_recover_answer`` for the fallback that then applies.
    """
    text = output.strip()
    if len(text) > _BOOKKEEPING_MAX_CHARS:
        # Long enough to plausibly contain the answer — do not clobber it.
        return False
    if not _FILE_REF_RE.search(text):
        # Does not even name a knowledge file the agent wrote.
        return False
    return bool(_BOOKKEEPING_RE.search(text))


def _recover_answer(output: str, persisted: list[tuple[str, str]]) -> str:
    """Return *output*, unless it is only a file-write acknowledgement
    with no answer text AND the consult persisted a knowledge file —
    then return the last persisted body so the caller never receives
    an empty confirmation (see ``_is_bookkeeping_only``).
    """
    if not persisted or not _is_bookkeeping_only(output):
        return output
    name, body = persisted[-1]
    log.warning(
        "web_knowledge final reply was only a bookkeeping confirmation "
        "(%r); returning content persisted to %s instead",
        output.strip()[:80],
        name,
    )
    return (
        "[web_knowledge] the sub-agent's final reply was only a "
        f"file-write confirmation (the caller sees only that message, never "
        f"the file). Returning the content it persisted to `{name}` instead:\n\n"
        f"{body}"
    )


# ---------------------------------------------------------------------------
# Runner — the single mockable seam
# ---------------------------------------------------------------------------


async def run_web_knowledge(
    *,
    settings: Settings,
    question: str,
) -> str:
    """Run one multi-turn consult and return the agent's answer.

    Degrades to a short error string on any failure — never raises;
    the calling coordinator can carry on.
    """
    from .base import level_uses_claude

    # web_knowledge runs on the flash tier (level 1). An explicit
    # ``web_knowledge_model`` alias only overrides the model NAME, not the
    # provider slot — the failover tracker still picks the slot, so the
    # level drives the Claude-vs-OpenRouter routing decision.
    level = 1
    on_claude = level_uses_claude(level)

    # The OpenRouter key is required ONLY for the OpenRouter path. On the
    # default (keyless Claude SDK) slot the consult runs through the SDK's
    # own tool loop and needs no key, so don't short-circuit there.
    if not on_claude and not get_secrets().openrouter_api_key:
        return "web_knowledge unavailable: OPENROUTER_API_KEY is not set"

    # Reset the per-consult web_fetch budget so this consult — and every
    # web_research sub-agent it fans out to — shares one fresh fetch/byte
    # allowance. The counter is a process-global with the same single-
    # threaded-use assumption as web_tools._cache (the tool runs inside
    # the agent's synchronous loop); concurrent consults in one process
    # would interleave, an accepted limitation consistent with _cache.
    from .web_tools import reset_web_fetch_budget

    reset_web_fetch_budget()

    # Per-consult record of knowledge files the agent persists, so the
    # runner can fall back to the file body if the final message is only
    # a bookkeeping confirmation (see _recover_answer).
    persisted: list[tuple[str, str]] = []

    # Lazy: keep the test suite hermetic, the core import-light.
    from pydantic_ai import Agent
    from pydantic_ai.exceptions import UsageLimitExceeded
    from pydantic_ai.usage import UsageLimits

    from .base import (
        _aclose_async_client,
        build_openrouter_model,
        build_subagent,
    )
    from .retry import acall_with_retry

    index = _build_index(settings)
    request_limit = settings.web_knowledge_request_limit
    system_prompt = _SYSTEM_PROMPT_TEMPLATE.format(
        index=index,
        stale_days=settings.web_knowledge_stale_days,
        cache_ttl_hours=settings.web_knowledge_cache_ttl_hours,
        request_limit=request_limit,
        request_limit_minus_2=max(1, request_limit - 2),
    )
    tools = _make_tools(settings, persisted=persisted)

    if on_claude:
        _log_claude_route_once(level)
        # The default slot resolves to the keyless Claude SDK, whose model
        # rejects pydantic-ai function tools ("ClaudeSDKModel does not
        # support function/tool calling" — same class as the trace-review
        # inspector, mill #3205). Route through the SDK's own tool loop via
        # build_subagent: the knowledge-file and web_search tools become
        # injected MCP tools, exactly like the explore scout. The SDK loop
        # warns on and drops pydantic-ai usage_limits, so pass none.
        agent, client = build_subagent(
            settings,
            level=level,
            system_prompt=system_prompt,
            tools=tools,
            name="web_knowledge",
        )
        limits: UsageLimits | None = None
    else:
        model, client = build_openrouter_model(
            settings.web_knowledge_model if settings.web_knowledge_model else level
        )
        agent = Agent(
            model=model,
            system_prompt=system_prompt,
            output_type=str,
            tools=tools,
            name="web_knowledge",
            retries=2,
        )
        limits = UsageLimits(request_limit=request_limit)

    run_kwargs: dict[str, Any] = {} if limits is None else {"usage_limits": limits}
    try:
        with trace_stage("ask_web_knowledge"):
            result = await acall_with_retry(
                lambda: agent.run(question, **run_kwargs),
                what="web_knowledge",
            )
        return _recover_answer(str(result.output), persisted)
    except UsageLimitExceeded as e:
        log.warning("web_knowledge budget exhausted: %s", e)
        return (
            "web_knowledge budget exhausted: the sub-agent ran out of "
            f"model requests (limit {request_limit}). "
            "Do NOT retry the same question — use a fallback approach "
            "(consult_expert or local research) instead."
        )
    except Exception as e:
        log.warning("web_knowledge failed: %s", e)
        return f"web_knowledge failed: {e}"
    finally:
        # ``client`` is None on the Claude SDK path (the CLI is the
        # transport); only the OpenRouter path has an httpx client to close.
        if client is not None:
            await _aclose_async_client(client)


# ---------------------------------------------------------------------------
# Tool wrapper — exposed to refine / implement / answer / etc.
# ---------------------------------------------------------------------------


def make_ask_web_knowledge_tool(
    settings: Settings,
    *,
    block_reason: str | None = None,
):
    """Build the ``ask_web_knowledge`` tool that calling agents use as
    their single gateway to the internet. Other agents do NOT receive
    a direct ``web_search`` tool — only this gateway.

    When *block_reason* is set the tool returns it immediately
    (no ``run_web_knowledge`` call, no web budget spent) — the
    caller uses this to disable web consultation for drafts that
    are internal toolchain failures (CI/type/lint/test), where
    web-searching wastes turns on irrelevant results.  The tool
    is still registered in ``ToolRegistry`` so the prompt-tool-
    consistency guard is not tripped.
    """

    async def ask_web_knowledge(question: str) -> str:
        """Ask the web-knowledge agent ONE focused question about a
        library, framework, API, or technical fact.

        The web-knowledge agent owns a mill-global Markdown knowledge
        base (one file per library + a general-memory file). It
        decides whether the cached files cover your question or
        whether it needs to web-search for fresh information. After
        answering it typically updates its files so the next consult
        can answer from cache.

        Prefer ONE focused question per call (e.g. "what exceptions
        does imaplib.login raise on Gmail?"). Avoid stuffing multiple
        topics into one question — the cached note is then harder
        to retrieve from.

        BUDGET: Each ask_web_knowledge call has a limited request
        budget and a shared 15-page fetch budget (2 MB total text
        body) per consult. Prefer explore() for repo-local questions
        — ask_web_knowledge is for external APIs/frameworks. If the
        question is about code in a private org repo, skip it — web
        search cannot reach private repos.

        Args:
            question: A focused question. The web-knowledge agent
                figures out which library file (if any) to read and
                whether to refresh from the web.
        """
        rl = settings.web_knowledge_request_limit
        if ask_web_knowledge.__doc__ is not None:
            ask_web_knowledge.__doc__ = ask_web_knowledge.__doc__.replace(
                "a limited request budget",
                f"a limited request budget ({rl} model turns)",
            )
        if block_reason is not None:
            return block_reason
        return await run_web_knowledge(settings=settings, question=question)

    from .tool_registry import ToolInfo, ToolRegistry

    ToolRegistry.register(
        ToolInfo(
            name="ask_web_knowledge",
            description=(
                "Ask the web-knowledge agent ONE focused question about a "
                "library, framework, API, or technical fact. The agent "
                "owns a per-repo knowledge base and decides whether to "
                "answer from cache or web-search. This is your ONLY route "
                "to the internet — there is no direct web_search tool. "
                f"BUDGET: {settings.web_knowledge_request_limit} model turns "
                "+ 15-page fetch budget per consult. "
                "Prefer explore() for repo-local questions."
            ),
            category="exploration",
            parameters={
                "question": "str (one focused factual question)",
            },
        )
    )

    return ask_web_knowledge


__all__ = [
    "make_ask_web_knowledge_tool",
    "reset_trace_web_search_budget",
    "run_web_knowledge",
]
