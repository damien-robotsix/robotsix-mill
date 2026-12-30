"""Tests for the shell-command tools of ``robotsix_mill.agents.fs_tools`` —
``run_command`` / ``parallel_commands``, the abandoned-stage guard, and the
missing-lint-tool result helper. Split out of test_fs_tools.py (module-size)."""

import asyncio

import pytest

from robotsix_mill import sandbox
from robotsix_mill.agents.fs_tools import (
    build_fs_tools,
    missing_lint_tool_result,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build(root, settings):
    """Return the 6 tools as a name→callable dict."""
    tools = build_fs_tools(root, settings)
    return {t.__name__: t for t in tools}


# ===================================================================
# run_command
# ===================================================================


class TestRunCommand:
    def test_echo_hello(self, tmp_path, settings, fake_sandbox):
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)
        result = tools["run_command"]("echo hello")
        assert result == "exit=0\nhello\n"

    def test_accepts_description_label(self, tmp_path, settings, fake_sandbox):
        """A Claude Code-style ``description`` label must not fail schema
        validation (regression: 2026-09-07 implement turns rejected with
        "Additional properties are not allowed ('description' was unexpected)").
        The check goes through the real tool schema, not the Python call: on
        the claude_sdk path the schema is validated BEFORE the function body.
        """
        from pydantic_ai import Tool

        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)
        schema = Tool(tools["run_command"]).tool_def.parameters_json_schema
        assert "description" in schema["properties"]
        assert schema.get("required") == ["command"]
        result = tools["run_command"]("echo hello", description="say hello")
        assert result == "exit=0\nhello\n"

    def test_accepts_timeout_label(self, tmp_path, settings, fake_sandbox):
        """``timeout`` is accepted and ignored like ``description`` — two
        implement turns on 2026-09-08 sent ``"timeout": "300000"`` and were
        rejected at the schema level."""
        from pydantic_ai import Tool

        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)
        schema = Tool(tools["run_command"]).tool_def.parameters_json_schema
        assert "timeout" in schema["properties"]
        assert schema.get("required") == ["command"]
        result = tools["run_command"]("echo hello", timeout="300000")
        assert result == "exit=0\nhello\n"

    def test_false_nonzero(self, tmp_path, settings, fake_sandbox):
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)
        result = tools["run_command"]("false")
        assert result == "exit=1\nfalse: command failed"

    def test_sandbox_error(self, tmp_path, settings, monkeypatch):
        """When sandbox.run raises SandboxError, the tool catches it
        and returns a string — never propagates the exception."""
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)

        def _raise(*a, **kw):
            raise sandbox.SandboxError("boom")

        monkeypatch.setattr(sandbox, "run", _raise)
        result = tools["run_command"]("anything")
        assert isinstance(result, str)
        assert "sandbox error" in result.lower()
        assert "boom" in result

    def test_root_not_cloned(self, tmp_path, settings, fake_sandbox):
        root = tmp_path / "nonexistent"
        tools = _build(root, settings)
        result = tools["run_command"]("echo hi")
        assert isinstance(result, str)
        assert "not been cloned yet" in result.lower()

    def test_delegates_to_sandbox_correctly(self, tmp_path, settings, monkeypatch):
        """Verify run_command passes the right args to sandbox.run."""
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)
        cap = {}

        def _capture(
            command, *, repo_dir, settings, epic_workspace_path=None, **kwargs
        ):
            cap["command"] = command
            cap["repo_dir"] = repo_dir
            cap["settings"] = settings
            cap["epic_workspace_path"] = epic_workspace_path
            cap["sandbox_image"] = kwargs.get("sandbox_image")
            return (0, "ok")

        monkeypatch.setattr(sandbox, "run", _capture)
        result = tools["run_command"]("pytest tests/test_x.py")
        assert result == "exit=0\nok"
        assert cap["command"] == "pytest tests/test_x.py"
        assert cap["repo_dir"] == root
        assert cap["settings"] is settings
        # No sandbox_image passed to build_fs_tools → forwarded as None.
        assert cap["sandbox_image"] is None

    def test_run_command_forwards_sandbox_image(self, tmp_path, settings, monkeypatch):
        """build_fs_tools(sandbox_image=...) threads the image into the
        run_command tool's sandbox.run call."""
        root = tmp_path / "repo"
        root.mkdir()
        tools = {
            t.__name__: t
            for t in build_fs_tools(
                root, settings, sandbox_image="ros:rolling-ros-base"
            )
        }
        cap = {}

        def _capture(command, *, repo_dir, settings, **kwargs):
            cap["sandbox_image"] = kwargs.get("sandbox_image")
            return (0, "ok")

        monkeypatch.setattr(sandbox, "run", _capture)
        tools["run_command"]("pytest tests/test_x.py")
        assert cap["sandbox_image"] == "ros:rolling-ros-base"

    def test_empty_output_success(self, tmp_path, settings, fake_sandbox):
        """Successful command with no output returns a friendly message."""
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)
        result = tools["run_command"]("true")
        assert result == "Your command ran successfully and did not produce any output."

    def test_empty_output_failure(self, tmp_path, settings, monkeypatch):
        """Failed command with no output returns an informative message."""
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)

        def _empty_fail(*a, **kw):
            return (2, "")

        monkeypatch.setattr(sandbox, "run", _empty_fail)
        result = tools["run_command"]("failing-command")
        assert result == "The command failed with exit code 2 and produced no output."

    # -- run_command full-suite guard ---------------------------------------

    @pytest.mark.parametrize(
        "command",
        [
            "pytest",
            "pytest -q",
            "pytest tests/",
            "pytest tests -x -q",
            "python -m pytest .",
            "uv run pytest -q",
            "uv run --frozen pytest tests/ --tb=short",
            "uv run ruff check . && uv run pytest",
            ".venv/bin/pytest -x",
            "UV_MALWARE_CHECK=0 uv run pytest tests",
            "uv run ruff check .&&uv run pytest -q",
            "cd repo; pytest tests/",
            # An in-word `#` is not a comment in the shell.
            "echo ok#x && pytest",
            "foo#bar; pytest tests",
            # A shlex error elsewhere must not disable the guard.
            "pytest; echo x\\",
            "pytest tests && echo 'unbalanced",
        ],
    )
    def test_refuses_full_suite_pytest(self, tmp_path, settings, fake_sandbox, command):
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)
        result = tools["run_command"](command)
        assert "REFUSED" in result
        assert "WHOLE test suite" in result

    @pytest.mark.parametrize(
        "command",
        [
            "pytest tests/agents/test_fs_tools.py -q",
            "pytest tests/sandbox -x",
            "pytest tests/x.py::TestY::test_z",
            "uv run pytest -k full_suite -q",
            "python -m pytest tests/foo -m 'not slow'",
            "uv run pytest --lf",
            "pytest --collect-only -q",
            "uv run ruff check src && uv run pytest tests/agents -q",
            "uv run mypy src/ --strict",
            "git diff --stat",
            # Quoted `|` is a regex alternation, not a pipe (trace fdb0241e).
            'grep -rn -E "ruff|mypy|pytest|playwright|python-ci" .github/',
            "git grep -n -E 'ruff|pytest'",
        ],
    )
    def test_allows_targeted_pytest_and_other_commands(
        self, tmp_path, settings, fake_sandbox, command
    ):
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)
        result = tools["run_command"](command)
        assert "WHOLE test suite" not in result

    def test_full_suite_guard_can_be_disabled(self, tmp_path, fake_sandbox):
        from robotsix_mill.config import Settings

        root = tmp_path / "repo"
        root.mkdir()
        s = Settings(data_dir=str(tmp_path), run_command_refuse_full_suite="false")
        tools = _build(root, s)
        assert "REFUSED" not in tools["run_command"]("pytest tests/")

    # -- run_command loop-detection tests ----------------------------------

    def test_refuses_exact_duplicate_command(self, tmp_path, settings, fake_sandbox):
        """Running the exact same command twice returns a REFUSED string."""
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)
        result1 = tools["run_command"]("echo hello")
        assert result1 == "exit=0\nhello\n"
        result2 = tools["run_command"]("echo hello")
        assert "REFUSED" in result2
        assert "already ran this exact command" in result2

    def test_refuses_grep_loop_same_file(self, tmp_path, settings, fake_sandbox):
        """After 8+ DISTINCT grep commands on the same file, the next grep on
        that file is refused (byte-identical repeats are refused separately)."""
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)

        # 8 DISTINCT greps on the same file are allowed.
        for i in range(8):
            r = tools["run_command"](f"grep -n 'sym{i}' src/foo.py")
            assert "REFUSED" not in r
        # The 9th distinct grep on the same file trips the counter guard.
        result = tools["run_command"]("grep -n 'class Baz' src/foo.py")
        assert "REFUSED" in result
        assert "distinct grep commands against" in result
        assert "src/foo.py" in result

    def test_grep_loop_under_threshold_allowed_large_file(
        self, tmp_path, settings, fake_sandbox
    ):
        """Legitimate large-file exploration: up to 7 DISTINCT greps on one
        file are allowed (regression guard against the old threshold of 3 that
        bricked real work)."""
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)

        for i in range(7):
            r = tools["run_command"](f"grep -n 'symbol{i}' src/big.py")
            assert "REFUSED" not in r

    def test_grep_loop_different_files_allowed(self, tmp_path, settings, fake_sandbox):
        """Grep commands on different files are not refused."""
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)

        tools["run_command"]("echo one")
        tools["run_command"]("echo two")
        tools["run_command"]("grep -n 'def foo' src/a.py")
        tools["run_command"]("grep -n 'def bar' src/b.py")
        result = tools["run_command"]("grep -n 'class Baz' src/c.py")
        assert "REFUSED" not in result

    def test_non_grep_commands_do_not_trigger_loop(
        self, tmp_path, settings, fake_sandbox
    ):
        """Non-grep commands (echo, ls, etc.) don't trigger the file-loop guard."""
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)

        for i in range(7):
            result = tools["run_command"](f"echo run{i}")
            assert "REFUSED" not in result

    def test_non_grep_commands_allowed_after_grep_loop(
        self, tmp_path, settings, fake_sandbox
    ):
        """Once 3+ greps hit the same file, non-grep commands must still run.

        Regression test: the guard used to refuse *every* subsequent
        command (git commit, echo, ...) once the grep threshold was
        reached, permanently bricking the session."""
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)

        tools["run_command"]("grep -n 'def foo' src/foo.py")
        tools["run_command"]("grep -n 'def bar' src/foo.py")
        tools["run_command"]("grep -n 'class Qux' src/foo.py")
        tools["run_command"]("echo hello")
        for cmd in ("git commit -m 'fix'", "git push", "ls -la", "echo done"):
            result = tools["run_command"](cmd)
            assert "REFUSED" not in result, cmd

    def test_grep_other_file_allowed_after_grep_loop(
        self, tmp_path, settings, fake_sandbox
    ):
        """3+ greps on one file must not block greps on a different file."""
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)

        tools["run_command"]("grep -n 'def foo' src/foo.py")
        tools["run_command"]("grep -n 'def bar' src/foo.py")
        tools["run_command"]("grep -n 'class Qux' src/foo.py")
        tools["run_command"]("echo hello")
        result = tools["run_command"]("grep -n 'class Baz' src/other.py")
        assert "REFUSED" not in result

    def test_loop_guard_only_after_threshold(self, tmp_path, settings, fake_sandbox):
        """The loop guard only activates after >= 5 total commands."""
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)

        # Only 3 grep commands on same file, total < 5 — no refusal.
        tools["run_command"]("grep -n 'def foo' src/foo.py")
        tools["run_command"]("grep -n 'def bar' src/foo.py")
        result = tools["run_command"]("grep -n 'class Baz' src/foo.py")
        assert "REFUSED" not in result

    # -- file-read dedup tests: sed/cat/awk re-reads of served content ---

    def test_refuses_sed_re_read_of_served_range(
        self, tmp_path, settings, fake_sandbox
    ):
        """After read_file serves a line range, sed re-reading the same
        range through run_command is refused."""
        root = tmp_path / "repo"
        root.mkdir()
        f = root / "src" / "foo.py"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("\n".join(f"line {i}" for i in range(1, 51)))

        tools = _build(root, settings)

        # Serve lines 10–19 via read_file.
        r = tools["read_file"](path="src/foo.py", offset=10, limit=10)
        assert "REFUSED" not in r
        assert "line 10" in r

        # sed -n '10,19p' re-reads the same range → refused.
        r = tools["run_command"]("sed -n '10,19p' src/foo.py")
        assert "REFUSED" in r
        assert "src/foo.py" in r
        assert "lines 10–19" in r

    def test_refuses_cat_re_read_of_served_full_file(
        self, tmp_path, settings, fake_sandbox
    ):
        """After read_file serves a full file, cat re-reading it is refused."""
        root = tmp_path / "repo"
        root.mkdir()
        f = root / "src" / "bar.py"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("hello\nworld\n")

        tools = _build(root, settings)

        # Full-file read.
        r = tools["read_file"](path="src/bar.py")
        assert "REFUSED" not in r

        # cat re-reads full file → refused.
        r = tools["run_command"]("cat src/bar.py")
        assert "REFUSED" in r
        assert "src/bar.py" in r
        assert "already loaded in full" in r

    def test_refuses_awk_re_read_of_served_range(
        self, tmp_path, settings, fake_sandbox
    ):
        """After read_file serves a line range, awk re-reading the same
        range through run_command is refused."""
        root = tmp_path / "repo"
        root.mkdir()
        f = root / "src" / "baz.py"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("\n".join(f"line {i}" for i in range(1, 31)))

        tools = _build(root, settings)

        # Serve lines 5–14 via read_file.
        r = tools["read_file"](path="src/baz.py", offset=5, limit=10)
        assert "REFUSED" not in r
        assert "line 5" in r

        # awk 'NR>=5&&NR<=14' re-reads the same range → refused.
        r = tools["run_command"]("awk 'NR>=5&&NR<=14' src/baz.py")
        assert "REFUSED" in r
        assert "src/baz.py" in r
        assert "lines 5–14" in r

    def test_sed_non_overlapping_range_allowed(self, tmp_path, settings, fake_sandbox):
        """sed on a range NOT covered by any prior read_file is allowed."""
        root = tmp_path / "repo"
        root.mkdir()
        f = root / "src" / "qux.py"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("\n".join(f"line {i}" for i in range(1, 51)))

        tools = _build(root, settings)

        # Serve only lines 10–19.
        r = tools["read_file"](path="src/qux.py", offset=10, limit=10)
        assert "REFUSED" not in r

        # sed -n '30,39p' targets lines 30–39 — NOT covered.
        r = tools["run_command"]("sed -n '30,39p' src/qux.py")
        assert "REFUSED" not in r

    def test_non_file_read_commands_not_affected(
        self, tmp_path, settings, fake_sandbox
    ):
        """Regular commands (echo, ls, git) are never treated as file reads."""
        root = tmp_path / "repo"
        root.mkdir()
        f = root / "src" / "mod.py"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x = 1\n")

        tools = _build(root, settings)

        # Prime _served_reads.
        tools["read_file"](path="src/mod.py")
        # Then repo-level commands must still work.
        for cmd in ("echo hello", "ls -la", "git status"):
            r = tools["run_command"](cmd)
            assert "REFUSED" not in r, cmd

    def test_refuses_head_re_read_of_served_range(
        self, tmp_path, settings, fake_sandbox
    ):
        """After read_file serves the first N lines, head -n N is refused."""
        root = tmp_path / "repo"
        root.mkdir()
        f = root / "src" / "head_test.py"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("\n".join(f"line {i}" for i in range(1, 21)))

        tools = _build(root, settings)

        # Serve first 10 lines.
        r = tools["read_file"](path="src/head_test.py", offset=1, limit=10)
        assert "REFUSED" not in r

        # head -n 10 re-reads the same range → refused.
        r = tools["run_command"]("head -n 10 src/head_test.py")
        assert "REFUSED" in r
        assert "src/head_test.py" in r
        assert "lines 1–10" in r

    def test_refuses_tail_re_read_of_served_range(
        self, tmp_path, settings, fake_sandbox
    ):
        """After read_file serves from line N onward, tail -n +N is refused."""
        root = tmp_path / "repo"
        root.mkdir()
        f = root / "src" / "tail_test.py"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("\n".join(f"line {i}" for i in range(1, 21)))

        tools = _build(root, settings)

        # Serve from line 10 onward.
        r = tools["read_file"](path="src/tail_test.py", offset=10, limit=None)
        assert "REFUSED" not in r

        # tail -n +10 re-reads the same range → refused.
        r = tools["run_command"]("tail -n +10 src/tail_test.py")
        assert "REFUSED" in r
        assert "src/tail_test.py" in r
        assert "lines 10 onward" in r


# ===================================================================
# Error-return semantics (the defining invariant)
# ===================================================================


class TestNeverRaises:
    """Every failure path returns a string — no exception ever escapes
    the tool closures."""

    def test_read_file_nonexistent_returns_str(self, tmp_path, settings):
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)
        result = tools["read_file"](path="no-such-file.txt")
        assert isinstance(result, str)
        assert "error" in result.lower()

    def test_write_file_bad_path_returns_str(self, tmp_path, settings):
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)
        result = tools["write_file"]("/absolute/path.txt", "x")
        assert isinstance(result, str)
        assert "error" in result.lower()

    def test_edit_file_bad_path_returns_str(self, tmp_path, settings):
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)
        result = tools["edit_file"]("/etc/hosts", "a", "b")
        assert isinstance(result, str)
        assert "error" in result.lower()

    def test_delete_file_bad_path_returns_str(self, tmp_path, settings):
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)
        result = tools["delete_file"]("/etc/hosts")
        assert isinstance(result, str)
        assert "error" in result.lower()

    def test_list_dir_bad_path_returns_str(self, tmp_path, settings):
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)
        result = tools["list_dir"]("/etc")
        assert isinstance(result, str)
        assert "error" in result.lower()

    def test_run_command_sandbox_error_returns_str(
        self, tmp_path, settings, monkeypatch
    ):
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)

        def _raise(*a, **kw):
            raise sandbox.SandboxError("infra failure")

        monkeypatch.setattr(sandbox, "run", _raise)
        result = tools["run_command"]("ls")
        assert isinstance(result, str)
        assert "error" in result.lower()

    def test_no_tool_ever_raises_on_root_not_cloned(self, tmp_path, settings):
        """Every tool must return an error string, not raise, when the
        root directory does not exist."""
        root = tmp_path / "nonexistent"
        tools = _build(root, settings)

        # All seven tools, every failure path returns a string
        for name, tool in tools.items():
            if name == "read_file":
                r = tool(path="f.txt")
            elif name == "write_file":
                r = tool("f.txt", "x")
            elif name == "edit_file":
                r = tool("f.txt", "a", "b")
            elif name == "delete_file":
                r = tool("f.txt")
            elif name == "list_dir":
                r = tool(".")
            elif name == "run_command":
                r = tool("echo hi")
            elif name == "parallel_commands":
                r = asyncio.run(tool(["echo hi"]))
            else:
                continue
            assert isinstance(r, str), f"{name} returned {type(r)}"
            assert "error" in r.lower(), f"{name}: {r!r}"


# ===================================================================
# parallel_commands
# ===================================================================


class TestParallelCommands:
    """Tests for the parallel_commands tool that batches independent
    shell commands for concurrent execution."""

    def test_empty_commands_returns_message(self, tmp_path, settings):
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)
        result = asyncio.run(tools["parallel_commands"]([]))
        assert "no commands provided" in result

    def test_single_command_runs(self, tmp_path, settings, monkeypatch):
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)

        def _fake_run(cmd, **kw):
            return (0, f"output: {cmd}")

        monkeypatch.setattr(sandbox, "run", _fake_run)
        result = asyncio.run(tools["parallel_commands"](["cat hello.txt"]))
        assert "exit=0" in result

    def test_command_alias_accepts_list_and_json_string(
        self, tmp_path, settings, monkeypatch
    ):
        """Models habitually send the singular ``command`` — as a real list
        or as a JSON-encoded list string (three schema rejections on
        2026-09-08). Both shapes must run like ``commands``."""
        from pydantic_ai import Tool

        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)
        schema = Tool(tools["parallel_commands"]).tool_def.parameters_json_schema
        assert {"commands", "command"} <= set(schema["properties"])
        assert not schema.get("required")

        def _fake_run(cmd, **kw):
            return (0, f"out: {cmd}")

        monkeypatch.setattr(sandbox, "run", _fake_run)
        result = asyncio.run(tools["parallel_commands"](command=["cat a.txt"]))
        assert "cat a.txt" in result
        result = asyncio.run(
            tools["parallel_commands"](command='["grep -rn foo .", "ls -la"]')
        )
        assert "grep -rn foo ." in result and "ls -la" in result
        bad = asyncio.run(tools["parallel_commands"](command="[not json"))
        assert bad.startswith("parallel_commands: `command` looked like a JSON list")

    def test_commands_plural_accepts_json_string(self, tmp_path, settings, monkeypatch):
        """The plural ``commands`` may also arrive as a JSON-encoded list
        string (live 2026-09-09: a haiku scout sent ``commands="\n[\n
        \"grep …\", …]"`` and the SDK schema rejected it before the body
        ran). The annotation must admit ``string`` and the body decode it."""
        from pydantic_ai import Tool

        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)
        schema = Tool(tools["parallel_commands"]).tool_def.parameters_json_schema
        types = {
            opt.get("type") for opt in schema["properties"]["commands"].get("anyOf", [])
        }
        assert {"array", "string", "null"} <= types, schema["properties"]["commands"]

        def _fake_run(cmd, **kw):
            return (0, f"out: {cmd}")

        monkeypatch.setattr(sandbox, "run", _fake_run)
        result = asyncio.run(
            tools["parallel_commands"](commands='\n[\n "grep -n foo a.py",\n "ls"\n]')
        )
        assert "grep -n foo a.py" in result and "ls" in result

    def test_multiple_independent_commands(self, tmp_path, settings, monkeypatch):
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)

        def _fake_run(cmd, **kw):
            return (0, f"out: {cmd}")

        monkeypatch.setattr(sandbox, "run", _fake_run)
        result = asyncio.run(tools["parallel_commands"](["cat a.txt", "cat b.txt"]))
        assert "exit=0" in result
        assert "cat a.txt" in result
        assert "cat b.txt" in result

    def test_results_are_labeled(self, tmp_path, settings, monkeypatch):
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)

        def _fake_run(cmd, **kw):
            return (0, f"out: {cmd}")

        monkeypatch.setattr(sandbox, "run", _fake_run)
        result = asyncio.run(tools["parallel_commands"](["echo one", "echo two"]))
        assert "[1/2]" in result
        assert "[2/2]" in result
        assert "one" in result
        assert "two" in result

    def test_exceeds_batch_cap_returns_error(self, tmp_path, settings):
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)
        result = asyncio.run(tools["parallel_commands"](["echo hi"] * 30))
        assert "at most" in result

    def test_sandbox_error_per_command(self, tmp_path, settings, monkeypatch):
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)

        def _fake_run(cmd, **kw):
            if cmd == "cmd-b":
                raise sandbox.SandboxError("infra failure")
            return (0, f"ok: {cmd}")

        monkeypatch.setattr(sandbox, "run", _fake_run)
        result = asyncio.run(tools["parallel_commands"](["cmd-a", "cmd-b", "cmd-c"]))
        assert "ok: cmd-a" in result
        assert "sandbox error" in result
        assert "ok: cmd-c" in result


# ===================================================================
# File-read cache
# ===================================================================

# --- trace_stage child-span test for run_command ------------------------


def test_trace_stage_run_command_nests_under_parent(
    tmp_path, settings, fake_sandbox, monkeypatch
):
    """run_command opens a child span named 'run_command' via trace_stage."""
    import contextlib

    from robotsix_mill.agents import fs_shell_tools, fs_tools

    spans: list[str] = []

    @contextlib.contextmanager
    def fake_trace_stage(name):
        spans.append(name)
        yield

    monkeypatch.setattr(fs_tools, "trace_stage", fake_trace_stage)
    monkeypatch.setattr(fs_shell_tools, "trace_stage", fake_trace_stage)
    root = tmp_path / "repo"
    root.mkdir()
    tools = {t.__name__: t for t in build_fs_tools(root, settings)}
    result = tools["run_command"]("echo hello")
    assert result == "exit=0\nhello\n"
    assert spans == ["run_command"]


class TestAbandonedStageGuard:
    def test_tools_raise_once_the_abandon_event_is_set(
        self, tmp_path, settings, monkeypatch
    ):
        import threading

        from robotsix_mill.sandbox import StageAbandonedError
        from robotsix_mill.sandbox._slots import sandbox_abandon

        root = tmp_path / "repo"
        root.mkdir()
        (root / "a.txt").write_text("alpha\n")
        tools = _build(root, settings)
        monkeypatch.setattr(sandbox, "run", lambda cmd, **kw: (0, "out"))

        ev = threading.Event()
        token = sandbox_abandon.set(ev)
        try:
            # Clear flag: tools work normally.
            assert "alpha" in tools["read_file"](path="a.txt")
            assert "exit=0" in tools["run_command"]("echo hi")
            ev.set()
            with pytest.raises(StageAbandonedError, match="abandoned"):
                tools["read_file"](path="a.txt")
            with pytest.raises(StageAbandonedError):
                tools["edit_file"]("a.txt", "alpha", "beta")
            with pytest.raises(StageAbandonedError):
                tools["run_command"]("echo again")
            with pytest.raises(StageAbandonedError):
                asyncio.run(tools["parallel_commands"](["echo a"]))
        finally:
            sandbox_abandon.reset(token)
        # No event in context → no-op guard (a fresh file: a.txt was already
        # served in full and read_file refuses re-reads by design).
        (root / "b.txt").write_text("bravo\n")
        assert "bravo" in tools["read_file"](path="b.txt")
        assert (root / "a.txt").read_text() == "alpha\n"


# ---------------------------------------------------------------------------
# Missing lint tool → structured skipped result
# ---------------------------------------------------------------------------


class TestMissingLintTool:
    @pytest.mark.parametrize(
        "out",
        [
            "sh: 1: actionlint: not found\n",
            "bash: actionlint: command not found\n",
            "bash: line 1: actionlint: command not found\n",
        ],
    )
    def test_shape(self, out):
        result = missing_lint_tool_result(127, out)
        assert result is not None
        assert result.splitlines()[0] == "skipped: missing tool actionlint"
        assert "exit=127" in result
        assert out.strip() in result

    def test_lists_every_missing_linter(self):
        out = "sh: 1: uvx: not found\nsh: 1: zizmor: not found\n"
        result = missing_lint_tool_result(127, out)
        assert result is not None
        assert result.splitlines()[:2] == [
            "skipped: missing tool uvx",
            "skipped: missing tool zizmor",
        ]

    def test_none_for_other_cases(self):
        # Not a lint tool, wrong exit code, or nothing missing.
        assert missing_lint_tool_result(127, "sh: 1: foo: not found\n") is None
        assert missing_lint_tool_result(1, "sh: 1: actionlint: not found\n") is None
        assert missing_lint_tool_result(0, "ok") is None

    def test_run_command_returns_skipped(self, tmp_path, settings, monkeypatch):
        root = tmp_path / "repo"
        root.mkdir()
        tools = _build(root, settings)
        monkeypatch.setattr(
            sandbox, "run", lambda *a, **kw: (127, "sh: 1: actionlint: not found\n")
        )
        result = tools["run_command"]("actionlint")
        assert result.startswith("skipped: missing tool actionlint\n")
