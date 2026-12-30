"""Shell-command tool builders for the implement agent.

``run_command`` and ``parallel_commands`` execute commands in an
isolated, network-less sandbox confined to the repo directory. This
module holds the shell-op cluster split out of ``fs_tools``: the
full-suite pytest guard, the missing-linter detection, and the two
shell tool closures.
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
from pathlib import Path
from typing import Any

from .. import sandbox
from ..config import Settings
from ..runtime.tracing import trace_stage

_PYTEST_TARGETED_FLAGS = frozenset(
    {
        "-k",
        "-m",
        "--lf",
        "--last-failed",
        "--ff",
        "--failed-first",
        "--deselect",
        "--co",
        "--collect-only",
        "--version",
        "--help",
        "-h",
        "--fixtures",
        "--markers",
    }
)
_PYTEST_SUITE_ROOTS = frozenset(
    {".", "./", "tests", "tests/", "test", "test/", "src", "src/"}
)


def full_suite_pytest_segment(command: str) -> str | None:
    """Return the shell segment of *command* that runs pytest over the WHOLE
    suite, or ``None`` when every pytest invocation is targeted.

    "Targeted" means at least one positional that is not a suite root
    (``tests``, ``.``, …) — a file, a directory below the root, a node id —
    or a selection flag (``-k``, ``-m``, ``--lf``, ``--deselect``,
    ``--collect-only``…). Recognised launchers: ``pytest``, ``py.test``,
    ``python -m pytest``, ``uv run [--frozen|--with X] pytest``,
    ``.venv/bin/pytest``. Segments are split on ``&&``, ``||``, ``;`` and
    ``|`` so ``uv run ruff check . && uv run pytest tests/x`` passes.
    """
    import shlex

    # Tokenise the WHOLE command first so operators inside quotes (e.g. the
    # alternation in ``grep -E "ruff|pytest"``) are not mistaken for pipes.
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    # The shell treats an in-word ``#`` (``foo#bar``) as a literal; shlex's
    # default commenters would swallow the rest of the line from there.
    lexer.commenters = ""
    segments: list[list[str]] = [[]]
    try:
        all_tokens = list(lexer)
    except ValueError:
        # Unbalanced quote / trailing backslash somewhere: fall back to a
        # naive operator split and check every segment that still parses,
        # so ``pytest; echo x\`` is not waved through.
        segments = []
        for raw in re.split(r"&&|\|\||;|\|", command):
            try:
                segments.append(shlex.split(raw, comments=False))
            except ValueError:
                continue
    else:
        for tok in all_tokens:
            if tok and set(tok) <= set("&|;"):
                segments.append([])
            else:
                segments[-1].append(tok)
    for tokens in segments:
        segment = shlex.join(tokens)
        # strip leading env assignments and launchers
        i = 0
        while i < len(tokens) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[i]):
            i += 1
        toks = tokens[i:]
        if not toks:
            continue
        if toks[0] == "uv" and len(toks) >= 2 and toks[1] == "run":
            j = 2
            while j < len(toks) and toks[j].startswith("-"):
                if toks[j] in ("--with", "--python", "-p") and j + 1 < len(toks):
                    j += 1
                j += 1
            toks = toks[j:]
        if not toks:
            continue
        prog = toks[0].rsplit("/", 1)[-1]
        if prog.startswith("python") and len(toks) >= 3 and toks[1] == "-m":
            prog = toks[2]
            args = toks[3:]
        elif prog in ("pytest", "py.test"):
            args = toks[1:]
        else:
            continue
        if prog not in ("pytest", "py.test"):
            continue
        targeted = False
        k = 0
        while k < len(args):
            a = args[k]
            if (
                a in _PYTEST_TARGETED_FLAGS
                or a.split("=", 1)[0] in _PYTEST_TARGETED_FLAGS
            ):
                targeted = True
                break
            if a.startswith("-"):
                # flags taking a value we must not mistake for a path
                if a in (
                    "-p",
                    "-o",
                    "-c",
                    "-W",
                    "--rootdir",
                    "--tb",
                    "-n",
                    "--maxfail",
                ) and k + 1 < len(args):
                    k += 1
            elif a not in _PYTEST_SUITE_ROOTS:
                targeted = True
                break
            k += 1
        if not targeted:
            return segment.strip()
    return None


def _coerce_command_list(command: list[str] | str) -> list[str] | str:
    """Turn ``parallel_commands``' ``command`` alias into a list of shell
    strings; a JSON-encoded list string is decoded. Returns an error string
    when the value cannot be interpreted as a list of commands.
    """
    if isinstance(command, list):
        return [str(c) for c in command]
    text = command.strip()
    if text.startswith("["):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, list) and all(isinstance(c, str) for c in parsed):
            return parsed
        return (
            "parallel_commands: `command` looked like a JSON list but could not "
            "be decoded — pass `commands` as a real list of shell strings"
        )
    return [text] if text else []


# Lint binaries whose absence must surface as a structured "skipped" result
# rather than a bare rc=127 the agent can paraphrase away. ``uvx`` is listed
# because linters are commonly run through it (``uvx zizmor``).
_LINT_TOOLS = frozenset(
    {
        "actionlint",
        "hadolint",
        "mypy",
        "ruff",
        "shellcheck",
        "uvx",
        "yamllint",
        "zizmor",
    }
)
# ``sh: 1: actionlint: not found`` (dash), ``bash: actionlint: command not
# found``, ``bash: line 1: zizmor: command not found``.
_NOT_FOUND_RE = re.compile(
    r"^(?:\S*sh: (?:line )?\d+: |\S*sh: )?([\w.+-]+): (?:command )?not found\s*$",
    re.MULTILINE,
)


def _parse_file_read_cmd(command: str) -> tuple[str, int, int | None] | None:
    """Parse shell commands that re-read file content.

    Returns ``(path, offset, limit)`` for recognized file-read
    commands, or ``None`` for anything else.  ``path`` is the
    raw (unresolved) path string from the command line.
    """
    stripped = command.strip()

    # sed -n '<start>,<end>p' <path>  /  sed -n '<start>p' <path>
    m = re.match(
        r"sed\s+(?:-[a-zA-Z]+\s+)*"
        r"['\"](\d+)(?:,(\d+|\$))?p['\"]\s+(.+)",
        stripped,
    )
    if m:
        start = int(m.group(1))
        end_str = m.group(2)
        path = m.group(3).strip().strip("'\"")
        if end_str is None:
            return (path, start, 1)
        if end_str == "$":
            return (path, start, None)
        end = int(end_str)
        if end < start:
            return None
        return (path, start, end - start + 1)

    # cat <path>
    m = re.match(r"cat\s+(.+)", stripped)
    if m:
        path = m.group(1).strip().strip("'\"")
        return (path, 1, None)

    # awk 'NR>=<start>&&NR<=<end>' <path>
    m = re.match(
        r"awk\s+['\"]NR>=(\d+)\s*&&\s*NR<=(\d+)['\"]\s+(.+)",
        stripped,
    )
    if m:
        start = int(m.group(1))
        end = int(m.group(2))
        path = m.group(3).strip().strip("'\"")
        if end < start:
            return None
        return (path, start, end - start + 1)

    # awk 'NR>=<start>' <path>  (from line to end)
    m = re.match(
        r"awk\s+['\"]NR>=(\d+)['\"]\s+(.+)",
        stripped,
    )
    if m:
        start = int(m.group(1))
        path = m.group(2).strip().strip("'\"")
        return (path, start, None)

    # head -n <N> <path>  /  head -<N> <path>  (first N lines)
    m = re.match(r"head\s+(?:-n\s+)?(\d+)\s+(.+)", stripped)
    if m:
        n = int(m.group(1))
        path = m.group(2).strip().strip("'\"")
        if n < 1:
            return None
        return (path, 1, n)

    # tail -n +<N> <path>  (from line N to end)
    m = re.match(r"tail\s+-n\s+\+(\d+)\s+(.+)", stripped)
    if m:
        start = int(m.group(1))
        path = m.group(2).strip().strip("'\"")
        return (path, start, None)

    return None


class _FsToolState:
    """Shared, per-invocation state for the fs/shell tool closures.

    One instance is created per ``build_fs_tools`` call and captured by
    every closure the sub-builders return, so they share a single
    file-content cache, per-path lock table, read counter, served-reads
    accumulator and command history — the mutable state the former
    single ``build_fs_tools`` closure held as local variables.
    """

    def __init__(
        self,
        root: Path,
        settings: Settings,
        *,
        extra_roots: list[Path] | None,
        sandbox_image: str | None,
        read_file_max_calls: int | None,
        write_blocked_prefixes: list[str] | None,
        explore_served_files: set[str] | None,
    ) -> None:
        self.root = root
        self.settings = settings
        self.extra_roots = extra_roots
        self.sandbox_image = sandbox_image
        self.read_file_max_calls = read_file_max_calls
        self.write_blocked_prefixes = write_blocked_prefixes
        self.explore_served_files = explore_served_files

        # In-memory file-content cache shared by all closures in this
        # build_fs_tools call.  Lifetime = one agent invocation.
        self.file_cache: dict[Path, str] = {}

        # Per-path locks serialising same-file mutations.  pydantic-ai
        # executes the tool calls of one model response concurrently, so
        # several edit_file calls on the SAME path can read the same
        # pre-edit baseline and the last write silently clobbers the
        # earlier ones — even though every call reported success.  Holding
        # a per-path lock across each read-modify-write makes a concurrent
        # batch of same-file edits transactional: every replacement
        # survives, applied in call order.
        self.file_locks: dict[Path, threading.Lock] = {}
        self.file_locks_guard = threading.Lock()

        # Per-invocation counter for read_file hard-cap enforcement.
        # When read_file_max_calls is set, each read_file call increments
        # this counter; calls beyond the cap return an error string.
        self.read_file_call_count: list[int] = [0]

        # Per-build accumulator of served read ranges for the closure-scoped
        # dedup guard on the Claude-SDK (ctx=None) path.  Keyed by resolved
        # path string (str(p.resolve())).  Each entry is a list of
        # (offset, limit) tuples recording every successfully-served range
        # for that path during this agent run.
        self.served_reads: dict[str, list[tuple[int, int | None]]] = {}

        # Per-build command history for run_command loop detection.
        # Tracks every command string executed so we can refuse exact
        # duplicates and detect when the agent is spinning on grep
        # commands against the same file.
        self.command_history: list[str] = []


def missing_lint_tool_result(rc: int, out: str) -> str | None:
    """Return the structured skipped result when a linter binary is missing.

    The shell exits 127 when a command is not found. If any missing command
    is a known lint tool, the lint did NOT run. The returned text starts
    with ``skipped: missing tool <name>``, a fixed marker the review prompt
    treats as a blocking gap for ``.github/workflows/**`` changes. Returns
    ``None`` when no known lint tool is missing.
    """
    if rc != 127:
        return None
    missing = sorted({m.group(1) for m in _NOT_FOUND_RE.finditer(out)} & _LINT_TOOLS)
    if not missing:
        return None
    head = "\n".join(f"skipped: missing tool {name}" for name in missing)
    return (
        f"{head}\n"
        "This lint did NOT run: the sandbox has no such binary. Copy the "
        "`skipped: missing tool …` line(s) verbatim into your final summary "
        "— review treats a skipped lint on `.github/workflows/**` changes "
        "as a blocking gap. Do not claim the lint passed.\n"
        f"exit={rc}\n{out}"
    )


def _build_shell_tools(state: _FsToolState) -> list[Any]:
    """Build the ``run_command`` and ``parallel_commands`` closures.

    Both capture the shared *state*'s served-reads accumulator and
    command history so the loop/dedup guards see the same view the file
    operations tools populate.  Returns the two closures in registry
    order.
    """
    root = state.root
    settings = state.settings
    sandbox_image = state.sandbox_image
    _served_reads = state.served_reads
    _command_history = state.command_history

    def run_command(
        command: str,
        description: str | None = None,
        timeout: int | str | None = None,
    ) -> str:
        """Run a shell command against the repository (tests, linters,
        build steps, generators, ...). Returns exit code + combined
        stdout/stderr (truncated). Runs in an isolated, network-less
        sandbox — no internet, nothing outside the repo is reachable.

        ``description`` is an optional short label of what the command
        does; it is accepted and ignored (Claude Code-style callers attach
        one by habit — live 2026-09-07, five implement turns were rejected
        with "Additional properties are not allowed ('description' was
        unexpected)" and had to retry). ``timeout`` is likewise accepted
        and ignored — the sandbox applies its own command deadline
        (two rejections on 2026-09-08 passed ``"timeout": "300000"``).

        Commands automatically execute in the repository root
        directory — the sandbox sets the working directory for you;
        never prefix commands with ``cd`` to an absolute path.
        Use ``cd <subdir> && …`` ONLY to target a specific
        subdirectory relative to the repo root.

        Note: the ``pytest --timeout`` flag is not available in this
        environment — use plain ``python -m pytest`` without it.

        For fast symbol/string search across the repository before
        reading files, use ``git grep <pattern>`` (or plain ``grep``
        when ``.git`` is absent).  Prefer this over exhaustive
        ``read_file`` loops — it finds the files that matter in one
        command so you can then ``read_file`` only those.
        """
        sandbox.raise_if_abandoned("run_command")
        # -- full-suite guard: the stage-owned gate runs the whole suite ----
        # -- once the agent stops; inside the loop it is pure waste. Live   --
        # -- (7d to 2026-08-29): 2,302 agent pytest runs = 91 h, single    --
        # -- traces running `pytest tests/` at 231 s, 509 s and 927 s, and --
        # -- every run > ~5 min expired the provider prompt cache so the   --
        # -- next turn re-sent the whole context uncached (58 % of fresh   --
        # -- input tokens on implement/ci_fix).                            --
        if getattr(settings, "run_command_refuse_full_suite", True):
            _full = full_suite_pytest_segment(command)
            if _full is not None:
                _command_history.append(command)
                return (
                    f"REFUSED (do NOT retry): {_full!r} runs the WHOLE test "
                    f"suite. The pipeline runs the full suite for you once "
                    f"you stop (and re-invokes you with a `test-failure` "
                    f"block if it fails). Run only the test files/nodes your "
                    f"diff touches (e.g. `pytest tests/<module>/test_x.py -q` "
                    f"or `-k <expr>`), then stop."
                )
        # -- loop guard: refuse exact duplicates and repeated grep on   --
        # -- the same file (the agent is spinning instead of answering). --
        if command in _command_history:
            return (
                f"REFUSED (do NOT retry): you already ran this exact "
                f"command ({command!r}) earlier in this session. "
                f"Synthesise from the output you already received "
                f"(scroll back in the conversation history) instead "
                f"of re-running it."
            )
        # Count DISTINCT greps per file (byte-identical repeats are already
        # refused above), and allow a generous number of them: a large source
        # file legitimately needs many DIFFERENT greps (distinct symbols /
        # regions). A threshold of 3 bricked real large-file work; only a
        # genuine storm of distinct probes on one file should trip this.
        _LOOP_FILE_THRESHOLD = 8
        _LOOP_TOTAL_MIN = 4
        if len(_command_history) >= _LOOP_TOTAL_MIN:
            # Extract file paths from all grep commands in history.
            def _file_of(cmd: str) -> str | None:
                parts = cmd.strip().split()
                for p in reversed(parts):
                    if p.startswith("-"):
                        continue
                    if "/" in p or (p.startswith(".") and len(p) > 1):
                        return p
                    if "." in p and not p.startswith("."):
                        return p
                return None

            # Only a grep command can trip the file-loop guard, and only
            # against the file it itself targets — non-grep commands (and
            # greps on other files) must never be refused by it.
            current_target = (
                _file_of(command)
                if ("grep" in command or "git grep" in command)
                else None
            )
            if current_target is not None:
                prior_greps = len(
                    {
                        c
                        for c in _command_history
                        if ("grep" in c or "git grep" in c)
                        and _file_of(c) == current_target
                    }
                )
                if prior_greps >= _LOOP_FILE_THRESHOLD:
                    _command_history.append(command)
                    return (
                        f"REFUSED (do NOT retry): you have already run "
                        f"{prior_greps} distinct grep commands against "
                        f"{current_target!r}. You have enough information "
                        f"to answer — synthesise what you've learned "
                        f"and return your answer now. Do NOT issue "
                        f"more grep commands on the same file."
                    )
        # -- file-read dedup: refuse sed/cat/awk/head/tail re-reads of ----
        # -- already-served file content (the agent is circumventing the   --
        # -- read_file dedup guard by reading through a shell command).    --
        _read_cmd = _parse_file_read_cmd(command)
        if _read_cmd is not None:
            raw_path, cmd_offset, cmd_limit = _read_cmd
            try:
                resolved = str((root / raw_path).resolve())
            except Exception:
                resolved = raw_path
            records = _served_reads.get(resolved, [])
            if records:
                req_end = (
                    cmd_offset + cmd_limit if cmd_limit is not None else float("inf")
                )
                for stored_offset, stored_limit in records:
                    cov_end = (
                        stored_offset + stored_limit
                        if stored_limit is not None
                        else float("inf")
                    )
                    if cmd_offset >= stored_offset and req_end <= cov_end:
                        if stored_offset == 1 and stored_limit is None:
                            return (
                                f"REFUSED (do NOT retry): {raw_path} "
                                f"— already loaded in full earlier in "
                                f"this conversation.  Scroll back to "
                                f"find it; synthesise from context "
                                f"instead of re-reading through a "
                                f"shell command."
                            )
                        else:
                            if stored_limit is None:
                                cov_range = f"lines {stored_offset} onward"
                            else:
                                cov_end_line = stored_offset + stored_limit - 1
                                cov_range = f"lines {stored_offset}–{cov_end_line}"
                            return (
                                f"REFUSED (do NOT retry): {raw_path} "
                                f"{cov_range} — already loaded earlier "
                                f"in this conversation.  Scroll back "
                                f"to find them; synthesise from "
                                f"context instead of re-reading "
                                f"through a shell command."
                            )
        _command_history.append(command)
        if not root.exists():
            return (
                "error: workspace repo directory does not exist — "
                "the repository has not been cloned yet"
            )
        try:
            with trace_stage("run_command"):
                rc, out = sandbox.run(
                    command,
                    repo_dir=root,
                    settings=settings,
                    sandbox_image=sandbox_image,
                )
        except sandbox.SandboxError as e:
            return f"sandbox error: {e}"
        skipped = missing_lint_tool_result(rc, out)
        if skipped is not None:
            return skipped
        if not out.strip():
            if rc == 0:
                return "Your command ran successfully and did not produce any output."
            return f"The command failed with exit code {rc} and produced no output."
        return f"exit={rc}\n{out}"

    # Maximum number of commands accepted per parallel_commands call.
    _PARALLEL_COMMANDS_BATCH_CAP = 20

    async def parallel_commands(
        commands: list[str] | str | None = None,
        command: list[str] | str | None = None,
    ) -> str:
        """Run several independent shell commands concurrently and return
        their combined output. Use this to batch multiple grep, find, or
        other independent lookups — commands that do NOT depend on each
        other's output — so they execute in parallel instead of one at a
        time. Each command runs in its own sandbox container; all start
        together and results are aggregated when the last one finishes.

        At most 20 commands per call. Commands that depend on a
        previous result must still use ``run_command`` sequentially.

        ``command`` is accepted as an alias of ``commands`` — either a
        list or a JSON-encoded list string (models habitually send the
        singular; three calls were schema-rejected on 2026-09-08). The
        plural ``commands`` also accepts a JSON-encoded list string (a
        haiku scout sent one on 2026-09-09 and was schema-rejected).
        """
        sandbox.raise_if_abandoned("parallel_commands")
        if commands is None and command is not None:
            commands = command
        if isinstance(commands, str):
            coerced = _coerce_command_list(commands)
            if isinstance(coerced, str):
                return coerced
            commands = coerced
        if not commands:
            return "parallel_commands: no commands provided"

        if len(commands) > _PARALLEL_COMMANDS_BATCH_CAP:
            return (
                f"parallel_commands: at most {_PARALLEL_COMMANDS_BATCH_CAP} "
                f"commands per call (received {len(commands)}). "
                "Split into smaller batches."
            )

        async def _run_one(idx: int, cmd: str) -> tuple[int, str, int, str]:
            try:
                rc, out = await asyncio.to_thread(
                    sandbox.run,
                    cmd,
                    repo_dir=root,
                    settings=settings,
                    sandbox_image=sandbox_image,
                )
            except sandbox.SandboxError as e:
                return (idx, cmd, -1, f"sandbox error: {e}")
            return (idx, cmd, rc, out)

        results = await asyncio.gather(
            *(_run_one(i, cmd) for i, cmd in enumerate(commands))
        )

        parts: list[str] = []
        for idx, cmd, rc, out in sorted(results, key=lambda r: r[0]):
            header = f"### [{idx + 1}/{len(commands)}] {cmd}"
            skipped = missing_lint_tool_result(rc, out)
            if skipped is not None:
                parts.append(f"{header}\n{skipped}")
            elif not out.strip():
                if rc == 0:
                    parts.append(f"{header}\nexit={rc}\n(no output)")
                else:
                    parts.append(
                        f"{header}\nexit={rc}\n"
                        f"The command failed with exit code {rc} "
                        f"and produced no output."
                    )
            else:
                parts.append(f"{header}\nexit={rc}\n{out}")
        return "\n\n".join(parts)

    return [run_command, parallel_commands]
