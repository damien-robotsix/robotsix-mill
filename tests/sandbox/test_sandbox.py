import itertools
import subprocess
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

from robotsix_mill import sandbox
from robotsix_mill.config import Settings


def _settings(tmp_path, **env):
    env.setdefault("data_dir", str(tmp_path))
    return Settings(**env)


# The PATH export sandbox.run() prepends to every effective command so
# that pip --user console scripts (installed under $HOME/.local/bin =
# /tmp/.local/bin) resolve in the sandbox.
PATH_EXPORT = 'export PATH="$HOME/.local/bin:/tmp/.local/bin:$PATH"; '


# Every command is always containerized — there is no local mode. These
# tests assert the isolation flags without needing a Docker daemon
# (subprocess.run is mocked).


def test_argv_is_isolated(tmp_path, monkeypatch):
    s = _settings(
        tmp_path,
        data_dir="/data",
        data_volume="mill_data",
        sandbox_image="python:3.14-slim",
        sandbox_proxy_url="",
    )
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout=b"ok", stderr=b"")

    # _repo_mount now checks repo_dir.exists(); mock it so the test
    # focuses on argv construction, not filesystem existence.
    monkeypatch.setattr(
        sandbox,
        "_repo_mount",
        lambda repo_dir, settings: [
            "--mount",
            "type=volume,src=mill_data,dst=/data/work/repo,volume-subpath=work/repo",
        ],
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    rc, out = sandbox.run("pytest -q", repo_dir="/data/work/repo", settings=s)

    a = seen["argv"]
    assert rc == 0
    assert out == "ok"
    assert a[:4] == ["docker", "run", "--rm", "--no-healthcheck"]
    assert "--network" in a
    assert a[a.index("--network") + 1] == "none"
    assert "--read-only" in a
    # named-volume case: ONLY the ticket's repo sub-path, not the root
    assert "type=volume,src=mill_data,dst=/data/work/repo,volume-subpath=work/repo" in a
    assert "mill_data:/data" not in a  # data-dir root NOT exposed
    assert a[a.index("-w") + 1] == "/data/work/repo"
    assert a[a.index("--entrypoint") + 1] == "sh"  # image ENTRYPOINT bypassed
    assert a[-3:] == ["python:3.14-slim", "-lc", PATH_EXPORT + "pytest -q"]


def test_sandbox_disables_inherited_healthcheck(tmp_path, monkeypatch):
    """A sandbox must never inherit the image's HEALTHCHECK.

    ``sandbox_image`` is routinely the mill image itself — that is what the
    deployed mill pins — and mill's Dockerfile declares
    ``HEALTHCHECK --interval=30s`` probing its own API on localhost:8077.
    Nothing serves that inside a sandbox, so the probe fails forever: Docker
    spawns a fresh CPython in every sandbox every 30s just to fail, and every
    sandbox reads ``(unhealthy)`` in ``docker ps``, which misleads triage.
    """
    s = _settings(
        tmp_path,
        data_dir="/data",
        data_volume="mill_data",
        sandbox_image="ghcr.io/damien-robotsix/robotsix-mill:main",
        sandbox_proxy_url="",
    )
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout=b"ok", stderr=b"")

    monkeypatch.setattr(
        sandbox,
        "_repo_mount",
        lambda repo_dir, settings: [
            "--mount",
            "type=volume,src=mill_data,dst=/data/work/repo,volume-subpath=work/repo",
        ],
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    sandbox.run("pytest -q", repo_dir="/data/work/repo", settings=s)

    assert "--no-healthcheck" in seen["argv"]


def test_sandbox_image_override(tmp_path, monkeypatch):
    s = _settings(
        tmp_path,
        data_dir="/data",
        sandbox_image="python:3.14-slim",
        sandbox_proxy_url="",
    )
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(
        sandbox, "_repo_mount", lambda repo_dir, settings: ["--mount", "x"]
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)

    # Per-repo override wins over settings.sandbox_image.
    sandbox.run(
        "pytest -q",
        repo_dir="/data/work/repo",
        settings=s,
        sandbox_image="ros:rolling-ros-base",
    )
    a = seen["argv"]
    assert a[a.index("--entrypoint") + 1] == "sh"
    assert a[a.index("--entrypoint") + 2] == "ros:rolling-ros-base"

    # None (omitted) → fall back to settings.sandbox_image.
    sandbox.run("pytest -q", repo_dir="/data/work/repo", settings=s)
    a = seen["argv"]
    assert a[a.index("--entrypoint") + 2] == "python:3.14-slim"


def test_path_export_prepended_for_plain_and_install(tmp_path, monkeypatch):
    """The -lc command string must begin with the pip --user scripts-dir
    PATH export for BOTH a plain command and an install_project=True
    command, so console scripts (e.g. yamllint via extra_sandbox_packages)
    resolve instead of dying with rc=127."""
    repo = tmp_path / "ticket"
    (repo / "src").mkdir(parents=True)
    (repo / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")

    s = _settings(
        tmp_path,
        data_dir=str(tmp_path),
        sandbox_data_mount=str(tmp_path),
        sandbox_proxy_url="http://sandbox-proxy:8888",
    )
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)

    # plain command (install_project=False)
    sandbox.run("yamllint --strict .", repo_dir=repo, settings=s)
    assert seen["argv"][-1].startswith(PATH_EXPORT)

    # install_project=True (the test gate)
    sandbox.run("yamllint --strict .", repo_dir=repo, settings=s, install_project=True)
    cmd = seen["argv"][-1]
    assert cmd.startswith(PATH_EXPORT)
    # the project install must run AFTER the export (so the export is in
    # effect for the install too)
    assert "pip install --user" in cmd[len(PATH_EXPORT) :]


def test_proxy_env_includes_no_proxy_for_loopback(tmp_path, monkeypatch):
    """When an egress proxy is configured, the sandbox must also set
    NO_PROXY for loopback so a repo's own localhost test server (e.g.
    auto-mail's test_server.py) isn't routed to the filtering proxy."""
    s = _settings(
        tmp_path,
        data_dir="/data",
        sandbox_image="python:3.14-slim",
        sandbox_network="mill-sandbox-net",
        sandbox_proxy_url="http://sandbox-proxy:8888",
    )
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(
        sandbox, "_repo_mount", lambda repo_dir, settings: ["--mount", "x"]
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    sandbox.run("true", repo_dir="/data/work/repo", settings=s)

    a = seen["argv"]
    assert "HTTP_PROXY=http://sandbox-proxy:8888" in a
    # loopback bypasses the proxy in both case spellings
    assert "NO_PROXY=localhost,127.0.0.1,::1" in a
    assert "no_proxy=localhost,127.0.0.1,::1" in a


def test_sandbox_never_exposes_management_plane(tmp_path, monkeypatch):
    """Regression (production-DB pollution incident): no bind/mount may
    expose the data-dir root, mill.db, the memory ledgers, or other
    tickets' workspaces — only THIS ticket's repo."""
    s = _settings(
        tmp_path,
        data_dir="/data",
        sandbox_data_mount="/host/.data",
        # Keep the shared package-cache mount out of the argv so the bind
        # assertion below sees only this ticket's repo mount, regardless of
        # whether the ambient data-dir happens to be writable.
        sandbox_package_cache=False,
    )
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    # _repo_mount now checks host_src.exists(); mock it so the test
    # focuses on isolation semantics, not filesystem existence.
    monkeypatch.setattr(
        sandbox,
        "_repo_mount",
        lambda repo_dir, settings: [
            "-v",
            "/host/.data/workspaces/T-1/repo:/data/workspaces/T-1/repo",
        ],
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    sandbox.run("true", repo_dir="/data/workspaces/T-1/repo", settings=s)
    a = seen["argv"]
    binds = [a[i + 1] for i, x in enumerate(a) if x in ("-v", "--mount")]
    assert binds == ["/host/.data/workspaces/T-1/repo:/data/workspaces/T-1/repo"]
    # no mount maps the data-dir root, and mill.db is never referenced
    assert not any(b.endswith(":/data") or "/host/.data:" in b for b in binds)
    assert "mill.db" not in " ".join(a)


def test_sandbox_refuses_repo_outside_data_dir(tmp_path):
    s = _settings(tmp_path, data_dir="/data")
    with pytest.raises(sandbox.SandboxError):
        sandbox.run("true", repo_dir="/etc", settings=s)
    with pytest.raises(sandbox.SandboxError):  # the data-dir root itself
        sandbox.run("true", repo_dir="/data", settings=s)


def test_sandbox_data_mount_overrides_volume(tmp_path, monkeypatch):
    s = _settings(
        tmp_path,
        data_dir="/data",
        data_volume="mill_data",
        sandbox_data_mount="/host/abs/.data",
    )
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    # _repo_mount now checks host_src.exists(); mock it so the test
    # focuses on argv construction, not filesystem existence.
    monkeypatch.setattr(
        sandbox,
        "_repo_mount",
        lambda repo_dir, settings: [
            "-v",
            "/host/abs/.data/work/repo:/data/work/repo",
        ],
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    sandbox.run("true", repo_dir="/data/work/repo", settings=s)
    a = seen["argv"]
    # bind case: host repo sub-path only — NOT the data-dir root
    assert "/host/abs/.data/work/repo:/data/work/repo" in a
    assert "/host/abs/.data:/data" not in a
    assert "mill_data:/data" not in a


def test_sandbox_resolves_relative_repo_dir_to_absolute(tmp_path, monkeypatch):
    """Regression: a relative repo_dir + relative data_dir used to flow
    through to docker run as ``-w .data/.../repo``, which Docker rejects
    with "needs to be an absolute path" (the BLOCKED bc-check ticket on
    2026-05-29 08:00 hit exactly this). The sandbox must call resolve()
    on both before emitting argv."""
    abs_data = tmp_path / "fake_data"
    abs_repo = abs_data / "board/work/repo"
    abs_repo.mkdir(parents=True)

    # Build settings with relative-style paths via attribute mutation so
    # we bypass Settings() YAML loading (which would need cwd=repo-root).
    s = _settings(tmp_path)
    s.data_dir = abs_data  # absolute, but we'll feed run() a relative path
    s.data_volume = "mill_data"

    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.chdir(abs_data.parent)  # safe: no YAML load happens here
    # Feed a RELATIVE repo_dir; the new code must resolve it to abs_repo.
    sandbox.run(
        "true",
        repo_dir=Path("fake_data/board/work/repo"),
        settings=s,
    )
    a = seen["argv"]
    workdir = a[a.index("-w") + 1]
    assert Path(workdir).is_absolute(), f"workdir must be absolute, got {workdir!r}"
    assert workdir == str(abs_repo)


def test_docker_missing_raises_sandbox_error(tmp_path, monkeypatch):
    s = _settings(tmp_path)

    def boom(*a, **k):
        raise FileNotFoundError("docker")

    monkeypatch.setattr(sandbox.subprocess, "run", boom)
    with pytest.raises(sandbox.SandboxError):
        sandbox.run("true", repo_dir=tmp_path, settings=s)


def test_docker_daemon_error_raises(tmp_path, monkeypatch):
    s = _settings(tmp_path)

    def fake_run(argv, **kw):
        return subprocess.CompletedProcess(argv, 125, stdout="", stderr=b"no daemon")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    with pytest.raises(sandbox.SandboxError):
        sandbox.run("true", repo_dir=tmp_path, settings=s)


def test_repo_mount_rejects_non_existent_source(tmp_path):
    """When the repo directory doesn't exist (not yet cloned), _repo_mount
    raises SandboxError before Docker ever sees the mount spec."""
    s = _settings(
        tmp_path,
        data_dir="/data",
        sandbox_data_mount="/host/.data",
    )
    # bind case: the (container-visible) repo dir doesn't exist.
    # We deliberately check repo_dir, NOT the host path string — the
    # host path isn't visible in the mill container's filesystem
    # (false negative -> "every sandbox call fails as not cloned").
    with pytest.raises(sandbox.SandboxError, match="repo directory does not exist"):
        sandbox._repo_mount(Path("/data/work/repo"), s)

    # named-volume case: the repo dir doesn't exist
    s2 = _settings(
        tmp_path,
        data_dir="/data",
        data_volume="mill_data",
    )
    with pytest.raises(sandbox.SandboxError, match="repo directory does not exist"):
        sandbox._repo_mount(Path("/data/work/repo"), s2)


def test_sandbox_injects_pythonpath_for_src_layout(tmp_path, monkeypatch):
    """When repo_dir has a src/ subdirectory, sandbox.run injects
    -e PYTHONPATH=src so the mounted source takes priority over any
    stale copy baked into the sandbox image's site-packages."""
    repo = tmp_path / "ticket"
    repo.mkdir()
    (repo / "src").mkdir()

    s = _settings(
        tmp_path,
        data_dir=str(tmp_path),
        sandbox_data_mount=str(tmp_path),
    )
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    sandbox.run("pytest -q", repo_dir=repo, settings=s)

    a = seen["argv"]
    pairs = list(itertools.pairwise(a))
    assert ("-e", "PYTHONPATH=src") in pairs, (
        f"-e PYTHONPATH=src not found as a flag pair in argv: {a}"
    )


def test_install_project_prefixes_pip_when_pyproject_and_proxy(tmp_path, monkeypatch):
    """The test gate (install_project=True) must prepend a --user pip
    install of the repo so its DECLARED deps are importable — the gate
    otherwise runs against the image's frozen site-packages and a
    new-dependency ticket fails forever with ModuleNotFoundError."""
    repo = tmp_path / "ticket"
    (repo / "src").mkdir(parents=True)
    (repo / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")

    s = _settings(
        tmp_path,
        data_dir=str(tmp_path),
        sandbox_data_mount=str(tmp_path),
        sandbox_proxy_url="http://sandbox-proxy:8888",
    )
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    sandbox.run("pytest -q", repo_dir=repo, settings=s, install_project=True)

    cmd = seen["argv"][-1]
    pip = "pip install --user --quiet --disable-pip-version-check"
    cleanup = "rm -rf build src/*.egg-info 2>/dev/null; "
    # Install is best-effort — command always runs regardless (no &&).
    # Disk-space guard is present.
    assert cmd.startswith(PATH_EXPORT + cleanup)
    assert "df -k /tmp" in cmd
    assert f'({pip} ".[dev]" 2>&1 || {pip} . 2>&1)' in cmd
    assert "sandbox project install failed" in cmd
    assert cmd.endswith("; pytest -q")


def test_install_project_noop_without_pyproject(tmp_path, monkeypatch):
    """No pyproject → nothing to install; command runs unchanged."""
    repo = tmp_path / "ticket"
    repo.mkdir()
    s = _settings(
        tmp_path,
        data_dir=str(tmp_path),
        sandbox_data_mount=str(tmp_path),
        sandbox_proxy_url="http://sandbox-proxy:8888",
    )
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    sandbox.run("pytest -q", repo_dir=repo, settings=s, install_project=True)
    assert seen["argv"][-1] == PATH_EXPORT + "pytest -q"


def test_install_project_noop_without_network(tmp_path, monkeypatch):
    """No egress proxy → pip can't reach PyPI; skip the install rather
    than turn a runnable gate into a guaranteed failure."""
    repo = tmp_path / "ticket"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    s = _settings(
        tmp_path,
        data_dir=str(tmp_path),
        sandbox_data_mount=str(tmp_path),
        sandbox_proxy_url="",
    )
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    sandbox.run("pytest -q", repo_dir=repo, settings=s, install_project=True)
    assert seen["argv"][-1] == PATH_EXPORT + "pytest -q"


def test_install_project_on_by_default(tmp_path, monkeypatch):
    """The default install_project=True ensures every sandbox.run caller
    (agent run_command, merge, etc.) gets the project install, so the
    workspace clone — not the image's frozen site-packages — is the
    imported tree.  Callers that must skip it pass install_project=False
    explicitly."""
    repo = tmp_path / "ticket"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    s = _settings(
        tmp_path,
        data_dir=str(tmp_path),
        sandbox_data_mount=str(tmp_path),
        sandbox_proxy_url="http://sandbox-proxy:8888",
    )
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    sandbox.run("git status", repo_dir=repo, settings=s)  # default install_project=True
    cmd = seen["argv"][-1]
    assert cmd.startswith(PATH_EXPORT)
    assert "pip install --user" in cmd[len(PATH_EXPORT) :]
    # Best-effort: command always runs.
    assert cmd.endswith("; git status")


def test_sandbox_no_pythonpath_without_src_layout(tmp_path, monkeypatch):
    """When repo_dir has no src/ subdirectory, no PYTHONPATH env var is
    injected into the Docker argv."""
    repo = tmp_path / "ticket"
    repo.mkdir()

    s = _settings(
        tmp_path,
        data_dir=str(tmp_path),
        sandbox_data_mount=str(tmp_path),
    )
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    sandbox.run("pytest -q", repo_dir=repo, settings=s)

    a = seen["argv"]
    assert not any("PYTHONPATH" in str(x) for x in a)


# ── Dockerfile provisioning ───────────────────────────────────────────


def test_dockerfile_installs_github_cli():
    """The sandbox image must bake in the GitHub CLI (`gh`) via the
    official apt source so tickets can drive push -> PR -> merge
    reproducibly. Asserted against the Dockerfile text so it's testable
    without a Docker daemon (the sandbox has neither network nor daemon)."""
    dockerfile = (
        Path(__file__).resolve().parents[2] / "sandbox" / "Dockerfile"
    ).read_text(encoding="utf-8")
    assert "cli.github.com" in dockerfile
    assert "install -y --no-install-recommends gh" in dockerfile
    # curl must remain (it fetches the keyring and is used elsewhere)
    assert "curl" in dockerfile


def test_dockerfile_bakes_in_dart_sdk():
    """The sandbox image must bake in a pinned Dart SDK so the implement
    agent can run `dart format` and commit reformatted Dart/Flutter files
    without operator intervention (the runtime egress proxy blocks
    storage.googleapis.com / dl.google.com / pub.dev, so it cannot be
    fetched at runtime). Asserted against the Dockerfile text so it's
    testable without a Docker daemon or network."""
    dockerfile = (
        Path(__file__).resolve().parents[2] / "sandbox" / "Dockerfile"
    ).read_text(encoding="utf-8")
    assert "ARG DART_VERSION=" in dockerfile
    assert "dart-archive" in dockerfile
    assert "dartsdk-linux-${DARCH}-release.zip" in dockerfile
    assert "/usr/local/bin/dart" in dockerfile
    assert "dart --version" in dockerfile


def test_dockerfile_bakes_in_fnm():
    """The sandbox image must bake in fnm (Fast Node Manager) so the
    implement/ci_fix agent can self-provision the Node major its repo
    declares (`.nvmrc` / engines) instead of being stuck on the baked
    Node 20.19.2 — repos whose real toolchain is a newer major otherwise
    can't run `npm ci` / `npm test` / `npm run build` in-sandbox. The
    fnm binary is fetched at BUILD time (full host network) and its SHA256
    verified. Asserted against the Dockerfile text so it's testable
    without a Docker daemon or network."""
    dockerfile = (
        Path(__file__).resolve().parents[2] / "sandbox" / "Dockerfile"
    ).read_text(encoding="utf-8")
    assert "ARG FNM_VERSION=" in dockerfile
    assert "Schniz/fnm" in dockerfile
    assert "fnm-linux.zip" in dockerfile
    assert "sha256sum -c" in dockerfile
    assert "/usr/local/bin/fnm" in dockerfile
    assert "fnm --version" in dockerfile


def test_dockerfile_bakes_in_workflow_linters_and_uvx():
    """Image smoke (text-level, no daemon): actionlint and zizmor are baked
    in at exact pins matching CI's lint-workflows gate, actionlint is
    built from a commit-verified source checkout, uvx is runtime-readable, and the build
    runs each tool's --version so a broken install fails the image build."""
    dockerfile = (
        Path(__file__).resolve().parents[2] / "sandbox" / "Dockerfile"
    ).read_text(encoding="utf-8")
    assert "ARG ZIZMOR_VERSION=1.31.1" in dockerfile
    assert '"zizmor==${ZIZMOR_VERSION}"' in dockerfile
    assert "ARG ACTIONLINT_VERSION=1.17.0" in dockerfile
    assert "ARG ACTIONLINT_COMMIT=" in dockerfile
    assert 'test "$(git rev-parse HEAD)" = "${ACTIONLINT_COMMIT}"' in dockerfile
    assert "COPY --from=actionlint-build /out/actionlint" in dockerfile
    assert "actionlint -version" in dockerfile
    assert "zizmor --version" in dockerfile
    assert "chmod a+rx /usr/local/bin/uv /usr/local/bin/uvx" in dockerfile
    assert "uvx --version" in dockerfile


# ── uv required-version pin ───────────────────────────────────────────


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ({"pyproject.toml": '[tool.uv]\nrequired-version = "==0.12.19"\n'}, "0.12.19"),
        ({"pyproject.toml": '[tool.uv]\nrequired-version = "0.12.19"\n'}, "0.12.19"),
        ({".uv-version": "0.11.2\n", "pyproject.toml": ""}, "0.11.2"),
        ({"pyproject.toml": '[tool.uv]\nrequired-version = ">=0.12"\n'}, None),
        ({"pyproject.toml": '[tool.uv]\nrequired-version = "0.1; rm -rf /"\n'}, None),
        ({"pyproject.toml": "[project]\nname = 'x'\n"}, None),
        ({"pyproject.toml": "not [valid toml"}, None),
        ({}, None),
    ],
)
def test_uv_required_version(tmp_path, files, expected):
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    assert sandbox._uv_required_version(tmp_path) == expected


def test_uv_pin_prefix_installs_pinned_uv_with_egress(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[tool.uv]\nrequired-version = "==0.12.19"\n'
    )
    s = _settings(tmp_path, sandbox_proxy_url="http://sandbox-proxy:8888")
    prefix = sandbox._uv_pin_prefix(tmp_path, s, "/sbxcache")
    assert '_mu_t="/sbxcache/uv-pinned/0.12.19"' in prefix
    assert '"uv==0.12.19"' in prefix
    assert 'export PATH="$_mu_t/bin:$PATH"' in prefix
    # Matching the pin, never bypassing the check.
    assert "UV_NO_VERSION_CHECK" not in prefix


def test_uv_pin_prefix_no_download_without_egress(tmp_path):
    (tmp_path / ".uv-version").write_text("0.12.19\n")
    s = _settings(tmp_path, sandbox_proxy_url="")
    prefix = sandbox._uv_pin_prefix(tmp_path, s, None)
    assert '_mu_t="/tmp/.mill-uv/0.12.19"' in prefix
    assert "pip install" not in prefix
    assert 'export PATH="$_mu_t/bin:$PATH"' in prefix


def test_uv_pin_prefix_empty_without_pin(tmp_path):
    s = _settings(tmp_path, sandbox_proxy_url="http://sandbox-proxy:8888")
    assert sandbox._uv_pin_prefix(tmp_path, s, "/sbxcache") == ""


def test_run_puts_pinned_uv_on_path(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".uv-version").write_text("0.12.19\n")
    s = _settings(tmp_path, sandbox_proxy_url="", sandbox_package_cache=False)
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout=b"ok", stderr=b"")

    monkeypatch.setattr(sandbox, "_repo_mount", lambda repo_dir, settings: [])
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    sandbox.run("uv --version", repo_dir=repo, settings=s)
    cmd = seen["argv"][-1]
    assert cmd.startswith(PATH_EXPORT + '_mu_t="/tmp/.mill-uv/0.12.19"; ')
    assert cmd.endswith("uv --version")


# ── Node runtime self-provisioning (fnm) ─────────────────────────────


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ({".nvmrc": "22\n"}, "22"),
        ({".nvmrc": "v22.14.0\n"}, "22.14.0"),
        ({".nvmrc": "lts/*\n"}, "lts/*"),
        ({".nvmrc": "lts/jod\n"}, "lts/jod"),
        ({"package.json": '{"engines":{"node":">=20.19"}}\n'}, "20"),
        ({"package.json": '{"engines":{"node":"^22.19.2"}}\n'}, "22"),
        ({"package.json": '{"engines":{"node":">=22.19 <23"}}\n'}, "22"),
        ({"package.json": '{"engines":{"node":"*"}}\n'}, None),
        (
            {
                "package-lock.json": (
                    '{"packages":{"node_modules/undici":'
                    '{"engines":{"node":">=22.19"}}}}\n'
                )
            },
            "22",
        ),
        ({}, None),
    ],
)
def test_node_version_spec(tmp_path, files, expected):
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    assert sandbox._node_version_spec(tmp_path) == expected


def test_node_version_spec_nvmrc_wins_over_manifests(tmp_path):
    """.nvmrc is the single source of truth even when package.json declares
    a different (lower) major."""
    (tmp_path / ".nvmrc").write_text("22\n")
    (tmp_path / "package.json").write_text('{"engines":{"node":">=20"}}\n')
    assert sandbox._node_version_spec(tmp_path) == "22"


def test_node_version_spec_max_major_across_manifests(tmp_path):
    """The highest lower-bound major across package.json and the lockfile
    dependency tree wins."""
    (tmp_path / "package.json").write_text('{"engines":{"node":">=18"}}\n')
    (tmp_path / "package-lock.json").write_text(
        '{"packages":{"node_modules/undici":{"engines":{"node":">=22.19"}}}}'
    )
    assert sandbox._node_version_spec(tmp_path) == "22"


def test_node_pin_prefix_provisions_with_egress(tmp_path):
    (tmp_path / ".nvmrc").write_text("22\n")
    s = _settings(tmp_path, sandbox_proxy_url="http://sandbox-proxy:8888")
    prefix = sandbox._node_pin_prefix(tmp_path, s, "/sbxcache")
    assert 'FNM_DIR="/sbxcache/fnm"' in prefix
    assert 'fnm install "22"' in prefix
    assert 'export PATH="$_fnm_bin:$PATH"' in prefix


def test_node_pin_prefix_no_download_without_egress(tmp_path):
    """No egress → no `fnm install` download attempted, but an already
    cached install still gets its bin dir prepended to PATH."""
    (tmp_path / ".nvmrc").write_text("22\n")
    s = _settings(tmp_path, sandbox_proxy_url="")
    prefix = sandbox._node_pin_prefix(tmp_path, s, None)
    assert 'FNM_DIR="/tmp/.mill-fnm"' in prefix
    assert "fnm install" not in prefix
    assert 'export PATH="$_fnm_bin:$PATH"' in prefix


def test_node_pin_prefix_empty_without_node_project(tmp_path):
    s = _settings(tmp_path, sandbox_proxy_url="http://sandbox-proxy:8888")
    assert sandbox._node_pin_prefix(tmp_path, s, "/sbxcache") == ""


def test_node_pin_prefix_warns_when_fnm_absent():
    """An image without fnm (older) must degrade with a warning, never
    crash — identical warn-and-continue contract to _uv_pin_prefix."""
    # The emitted shell snippet carries a `command -v fnm` guard and a
    # WARNING line, so a missing fnm can never fail the command.
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        repo = Path(d)
        (repo / ".nvmrc").write_text("22\n")
        s = _settings(repo, sandbox_proxy_url="")
        prefix = sandbox._node_pin_prefix(repo, s, "/sbxcache")
    assert "command -v fnm" in prefix
    assert "fnm not found" in prefix
    assert "WARNING:" in prefix


def test_run_puts_pinned_node_on_path(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".nvmrc").write_text("22\n")
    s = _settings(tmp_path, sandbox_proxy_url="", sandbox_package_cache=False)
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout=b"ok", stderr=b"")

    monkeypatch.setattr(sandbox, "_repo_mount", lambda repo_dir, settings: [])
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    sandbox.run("npm ci", repo_dir=repo, settings=s)
    cmd = seen["argv"][-1]
    # PATH export first, then the fnm prefix, before the user command.
    assert cmd.startswith(PATH_EXPORT + 'export FNM_DIR="/tmp/.mill-fnm"; ')
    assert cmd.endswith("npm ci")


# ── extra sandbox packages ────────────────────────────────────────────


def test_extra_packages_empty_list_no_prefix(tmp_path, monkeypatch):
    """Empty list → --read-only present, no install prefix in final command."""
    s = _settings(tmp_path, data_dir="/data", sandbox_proxy_url="")
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(
        sandbox, "_repo_mount", lambda repo_dir, settings: ["--mount", "x"]
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.setattr(sandbox, "load_extra_sandbox_packages", lambda repo_dir: [])
    sandbox.run("true", repo_dir="/data/work/repo", settings=s)

    a = seen["argv"]
    assert "--read-only" in a
    assert a[-1] == PATH_EXPORT + "true"


def test_extra_packages_pip_only_keeps_readonly(tmp_path, monkeypatch):
    """Only pip: packages → --read-only PRESENT, pip install in prefix, no apt."""
    # Disable the shared cache so the per-call `pip install --user` fallback
    # (not the cached-install path) is exercised deterministically.
    s = _settings(
        tmp_path, data_dir="/data", sandbox_proxy_url="", sandbox_package_cache=False
    )
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(
        sandbox, "_repo_mount", lambda repo_dir, settings: ["--mount", "x"]
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.setattr(
        sandbox, "load_extra_sandbox_packages", lambda repo_dir: ["pip:requests"]
    )
    sandbox.run("true", repo_dir="/data/work/repo", settings=s)

    a = seen["argv"]
    assert "--read-only" in a
    cmd = a[-1]
    assert "pip install --user" in cmd
    assert "requests" in cmd
    assert "apt-get" not in cmd


def test_tmp_tmpfs_mounted_exec(tmp_path, monkeypatch):
    """The /tmp tmpfs is mounted exec (Docker's default is noexec) so pip
    --user console scripts under $HOME/.local/bin can execute; nosuid/nodev
    hardening is retained."""
    s = _settings(tmp_path, data_dir="/data", sandbox_proxy_url="")
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(
        sandbox, "_repo_mount", lambda repo_dir, settings: ["--mount", "x"]
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.setattr(sandbox, "load_extra_sandbox_packages", lambda repo_dir: [])
    sandbox.run("true", repo_dir="/data/work/repo", settings=s)

    a = seen["argv"]
    tmpfs_indices = [i for i, x in enumerate(a) if x == "--tmpfs"]
    tmpfs_targets = {a[i + 1] for i in tmpfs_indices}
    # exec/nosuid/nodev still set; size= is appended (see sandbox_tmpfs_size).
    tmp_opts = next(t for t in tmpfs_targets if t.startswith("/tmp:"))
    assert {"exec", "rw", "nosuid", "nodev"} <= set(
        tmp_opts.split(":", 1)[1].split(",")
    )
    assert "/tmp" not in tmpfs_targets


def test_extra_packages_apt_drops_readonly(tmp_path, monkeypatch):
    """Any apt package → --read-only ABSENT, tmpfs mounts for apt dirs added."""
    s = _settings(tmp_path, data_dir="/data", sandbox_proxy_url="")
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(
        sandbox, "_repo_mount", lambda repo_dir, settings: ["--mount", "x"]
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.setattr(
        sandbox, "load_extra_sandbox_packages", lambda repo_dir: ["colcon"]
    )
    sandbox.run("true", repo_dir="/data/work/repo", settings=s)

    a = seen["argv"]
    assert "--read-only" not in a
    assert "--tmpfs" in a
    assert "/var/cache/apt" in a
    assert "/var/lib/apt/lists" in a
    assert "/var/lib/dpkg" in a


def test_extra_packages_apt_has_tmpfs_mounts(tmp_path, monkeypatch):
    """Apt packages → exact tmpfs paths are present in argv."""
    s = _settings(tmp_path, data_dir="/data", sandbox_proxy_url="")
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(
        sandbox, "_repo_mount", lambda repo_dir, settings: ["--mount", "x"]
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.setattr(
        sandbox, "load_extra_sandbox_packages", lambda repo_dir: ["apt:curl"]
    )
    sandbox.run("true", repo_dir="/data/work/repo", settings=s)

    a = seen["argv"]
    # Each --tmpfs flag should be followed by its mount path
    tmpfs_indices = [i for i, x in enumerate(a) if x == "--tmpfs"]
    tmpfs_targets = {a[i + 1] for i in tmpfs_indices}
    assert tmpfs_targets >= {
        "/var/cache/apt",
        "/var/lib/apt/lists",
        "/var/lib/dpkg",
    }


def test_extra_packages_prefix_order(tmp_path, monkeypatch):
    """Apt install block runs before pip block, both before user command."""
    s = _settings(tmp_path, data_dir="/data", sandbox_proxy_url="")
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(
        sandbox, "_repo_mount", lambda repo_dir, settings: ["--mount", "x"]
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.setattr(
        sandbox,
        "load_extra_sandbox_packages",
        lambda repo_dir: ["colcon", "pip:requests"],
    )
    sandbox.run("true", repo_dir="/data/work/repo", settings=s)

    cmd = seen["argv"][-1]
    apt_pos = cmd.find("apt-get")
    pip_pos = cmd.find("pip install")
    cmd_pos = cmd.rfind("true")
    assert apt_pos != -1
    assert pip_pos != -1
    assert apt_pos < pip_pos < cmd_pos, (
        f"expected apt ({apt_pos}) < pip ({pip_pos}) < command ({cmd_pos}) in: {cmd}"
    )


def test_extra_packages_error_resilience(tmp_path, monkeypatch):
    """Prefix uses || echo "WARNING:" guards for each package."""
    # Disable the shared cache so the per-call pip install path (which carries
    # the per-package WARNING guard) is exercised, not the cached-install path.
    s = _settings(
        tmp_path, data_dir="/data", sandbox_proxy_url="", sandbox_package_cache=False
    )
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(
        sandbox, "_repo_mount", lambda repo_dir, settings: ["--mount", "x"]
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.setattr(
        sandbox,
        "load_extra_sandbox_packages",
        lambda repo_dir: ["colcon", "pip:requests"],
    )
    sandbox.run("true", repo_dir="/data/work/repo", settings=s)

    cmd = seen["argv"][-1]
    assert '|| echo "WARNING: failed to install apt package:' in cmd
    assert '|| echo "WARNING: failed to install pip package:' in cmd


def test_extra_packages_bare_name_defaults_to_apt(tmp_path, monkeypatch):
    """Bare name colcon → treated as apt, not pip."""
    s = _settings(tmp_path, data_dir="/data", sandbox_proxy_url="")
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(
        sandbox, "_repo_mount", lambda repo_dir, settings: ["--mount", "x"]
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.setattr(
        sandbox, "load_extra_sandbox_packages", lambda repo_dir: ["colcon"]
    )
    sandbox.run("true", repo_dir="/data/work/repo", settings=s)

    cmd = seen["argv"][-1]
    assert "colcon" in cmd
    assert "apt-get install" in cmd
    assert "pip install" not in cmd


def test_extra_packages_prefix_stripped(tmp_path, monkeypatch):
    """pip:requests → pip install … requests (no 'pip:' in pkg name)."""
    s = _settings(tmp_path, data_dir="/data", sandbox_proxy_url="")
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(
        sandbox, "_repo_mount", lambda repo_dir, settings: ["--mount", "x"]
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.setattr(
        sandbox, "load_extra_sandbox_packages", lambda repo_dir: ["pip:requests"]
    )
    sandbox.run("true", repo_dir="/data/work/repo", settings=s)

    cmd = seen["argv"][-1]
    assert "requests" in cmd
    assert "pip:requests" not in cmd


def test_extra_packages_mixed_apt_and_pip(tmp_path, monkeypatch):
    """Both apt and pip blocks present in prefix."""
    s = _settings(tmp_path, data_dir="/data", sandbox_proxy_url="")
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(
        sandbox, "_repo_mount", lambda repo_dir, settings: ["--mount", "x"]
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.setattr(
        sandbox,
        "load_extra_sandbox_packages",
        lambda repo_dir: ["colcon", "pip:requests"],
    )
    sandbox.run("true", repo_dir="/data/work/repo", settings=s)

    cmd = seen["argv"][-1]
    assert "apt-get" in cmd
    assert "pip install" in cmd


def test_extra_packages_missing_config_noop(tmp_path, monkeypatch):
    """load_extra_sandbox_packages returns [] when no config → no prefix, --read-only kept."""
    s = _settings(tmp_path, data_dir="/data", sandbox_proxy_url="")
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(
        sandbox, "_repo_mount", lambda repo_dir, settings: ["--mount", "x"]
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.setattr(sandbox, "load_extra_sandbox_packages", lambda repo_dir: [])
    sandbox.run("true", repo_dir="/data/work/repo", settings=s)

    a = seen["argv"]
    assert "--read-only" in a
    assert a[-1] == PATH_EXPORT + "true"


# ── _has_uv_sources ──────────────────────────────────────────────────


def test_has_uv_sources_present(tmp_path):
    """pyproject.toml with a non-empty [tool.uv.sources] table → True."""

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(
        "[project]\nname = 'x'\n[tool.uv.sources]\n"
        "x = { git = 'https://github.com/org/x' }\n",
        encoding="utf-8",
    )
    assert sandbox._has_uv_sources(repo) is True


def test_has_uv_sources_absent(tmp_path):
    """pyproject.toml without [tool.uv.sources] → False."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(
        "[project]\nname = 'x'\n[tool.uv]\ndev-dependencies = []\n",
        encoding="utf-8",
    )
    assert sandbox._has_uv_sources(repo) is False


def test_has_uv_sources_empty_table(tmp_path):
    """[tool.uv.sources] header but no keys → False (len(sources) > 0
    guard)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(
        "[project]\nname = 'x'\n[tool.uv.sources]\n[tool.uv.dev-dependencies]\n",
        encoding="utf-8",
    )
    assert sandbox._has_uv_sources(repo) is False


def test_has_uv_sources_pep508_git_dep_no_sources_table(tmp_path):
    """PEP 508 ``@ git+https://`` direct reference but no
    [tool.uv.sources] → True (pip can't resolve git deps)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(
        "[project]\nname = 'x'\ndependencies = [\n"
        '  "some-pkg @ git+https://github.com/org/x.git@main",\n'
        "]\n",
        encoding="utf-8",
    )
    assert sandbox._has_uv_sources(repo) is True


def test_has_uv_sources_no_git_deps_no_sources_table(tmp_path):
    """No git deps and no [tool.uv.sources] → False."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(
        "[project]\nname = 'x'\ndependencies = ['requests>=2']\n",
        encoding="utf-8",
    )
    assert sandbox._has_uv_sources(repo) is False


def test_has_uv_sources_no_pyproject(tmp_path):
    """No pyproject.toml at all → False."""
    repo = tmp_path / "repo"
    repo.mkdir()
    assert sandbox._has_uv_sources(repo) is False


def test_has_uv_sources_malformed_toml(tmp_path):
    """Malformed TOML → False (graceful degradation)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(
        "[project]\nname = 'x'\n[broken =\n", encoding="utf-8"
    )
    assert sandbox._has_uv_sources(repo) is False


# ── _maybe_install_prefix with [tool.uv.sources] ─────────────────────


def test_maybe_install_prefix_uv_path(tmp_path):
    """With [tool.uv.sources] + uv.lock → emits uv sync --frozen --no-dev."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(
        "[project]\nname = 'x'\n[tool.uv.sources]\n"
        "x = { git = 'https://github.com/org/x' }\n",
        encoding="utf-8",
    )
    (repo / "uv.lock").write_text("", encoding="utf-8")

    s = _settings(
        tmp_path,
        data_dir=str(tmp_path),
        sandbox_data_mount=str(tmp_path),
        sandbox_proxy_url="http://sandbox-proxy:8888",
    )

    prefix = sandbox._maybe_install_prefix("pytest -q", repo, s)
    assert "uv sync --frozen --no-dev --quiet" in prefix
    # uv's OSV malware scan is disabled for the offline sandbox install
    # so it doesn't fail on the unreachable api.osv.dev endpoint.
    assert "UV_MALWARE_CHECK=0 uv sync --frozen --no-dev --quiet" in prefix
    assert "command -v uv" in prefix
    assert "WARNING: uv not found, falling back to pip" in prefix
    assert "rm -rf build src/*.egg-info" in prefix
    # Install is best-effort — command always runs regardless.
    assert prefix.endswith("; pytest -q")
    # Disk-space guard is present.
    assert "df -k /tmp" in prefix
    assert "avail" in prefix
    # Warning on install failure.
    assert "sandbox project install failed" in prefix


def test_maybe_install_prefix_drops_non_venv_dotvenv(tmp_path):
    """A ``.venv`` that is not a virtualenv (no ``pyvenv.cfg``) is removed
    before ``uv sync`` so uv can recreate it; a real venv is kept."""
    import shutil
    import subprocess

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "x"\n[tool.uv.sources]\nfoo = { git = "https://x" }\n',
        encoding="utf-8",
    )
    (repo / "uv.lock").write_text("", encoding="utf-8")
    s = _settings(
        tmp_path,
        data_dir=str(tmp_path),
        sandbox_data_mount=str(tmp_path),
        sandbox_proxy_url="http://sandbox-proxy:8888",
    )
    guard = "if [ -e .venv ] && [ ! -f .venv/pyvenv.cfg ]; then rm -rf .venv; fi; "
    prefix = sandbox._maybe_install_prefix("true", repo, s)
    assert guard + "UV_MALWARE_CHECK=0 uv sync" in prefix

    sh = shutil.which("sh")
    if sh is None:
        pytest.skip("no sh")
    (repo / ".venv" / "lib").mkdir(parents=True)
    subprocess.run([sh, "-c", guard], cwd=repo, check=True)
    assert not (repo / ".venv").exists()

    (repo / ".venv").mkdir()
    (repo / ".venv" / "pyvenv.cfg").write_text("home = /usr\n", encoding="utf-8")
    subprocess.run([sh, "-c", guard], cwd=repo, check=True)
    assert (repo / ".venv" / "pyvenv.cfg").exists()


def test_maybe_install_prefix_pep508_git_dep(tmp_path):
    """PEP 508 ``@ git+https://`` (no [tool.uv.sources]) + uv.lock →
    emits uv sync --frozen --no-dev."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(
        "[project]\nname = 'x'\ndependencies = [\n"
        '  "some-pkg @ git+https://github.com/org/x.git@main",\n'
        "]\n",
        encoding="utf-8",
    )
    (repo / "uv.lock").write_text("", encoding="utf-8")

    s = _settings(
        tmp_path,
        data_dir=str(tmp_path),
        sandbox_data_mount=str(tmp_path),
        sandbox_proxy_url="http://sandbox-proxy:8888",
    )

    prefix = sandbox._maybe_install_prefix("pytest -q", repo, s)
    assert "uv sync --frozen --no-dev --quiet" in prefix
    # uv's OSV malware scan is disabled for the offline sandbox install
    # so it doesn't fail on the unreachable api.osv.dev endpoint.
    assert "UV_MALWARE_CHECK=0 uv sync --frozen --no-dev --quiet" in prefix
    assert "command -v uv" in prefix
    assert "WARNING: uv not found, falling back to pip" in prefix
    assert "rm -rf build src/*.egg-info" in prefix
    # Install is best-effort — command always runs regardless.
    assert prefix.endswith("; pytest -q")
    # Disk-space guard is present.
    assert "df -k /tmp" in prefix
    assert "avail" in prefix
    # Warning on install failure.
    assert "sandbox project install failed" in prefix


def test_maybe_install_prefix_no_uv_sources_unchanged(tmp_path):
    """Without [tool.uv.sources] → emits pip install (unchanged behavior)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")

    s = _settings(
        tmp_path,
        data_dir=str(tmp_path),
        sandbox_data_mount=str(tmp_path),
        sandbox_proxy_url="http://sandbox-proxy:8888",
    )

    prefix = sandbox._maybe_install_prefix("pytest -q", repo, s)
    pip = "pip install --user --quiet --disable-pip-version-check"
    assert f'({pip} ".[dev]" 2>&1 || {pip} . 2>&1)' in prefix
    assert "rm -rf build src/*.egg-info" in prefix
    assert "uv sync" not in prefix
    # Install is best-effort — command always runs regardless.
    assert prefix.endswith("; pytest -q")
    # Disk-space guard is present.
    assert "df -k /tmp" in prefix
    # Warning on install failure.
    assert "sandbox project install failed" in prefix


def test_maybe_install_prefix_uv_lock_missing(tmp_path):
    """[tool.uv.sources] present but no uv.lock → falls back to pip."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(
        "[project]\nname = 'x'\n[tool.uv.sources]\n"
        "x = { git = 'https://github.com/org/x' }\n",
        encoding="utf-8",
    )
    # No uv.lock created.

    s = _settings(
        tmp_path,
        data_dir=str(tmp_path),
        sandbox_data_mount=str(tmp_path),
        sandbox_proxy_url="http://sandbox-proxy:8888",
    )

    prefix = sandbox._maybe_install_prefix("pytest -q", repo, s)
    pip = "pip install --user --quiet --disable-pip-version-check"
    assert f'({pip} ".[dev]" 2>&1 || {pip} . 2>&1)' in prefix
    assert "rm -rf build src/*.egg-info" in prefix
    assert "uv sync" not in prefix
    # Install is best-effort — command always runs regardless.
    assert prefix.endswith("; pytest -q")
    # Disk-space guard is present.
    assert "df -k /tmp" in prefix
    # Warning on install failure.
    assert "sandbox project install failed" in prefix


def test_maybe_install_prefix_uv_sources_no_proxy_noop(tmp_path):
    """[tool.uv.sources] present but no proxy → command unchanged
    (same as existing no-network behavior)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(
        "[project]\nname = 'x'\n[tool.uv.sources]\n"
        "x = { git = 'https://github.com/org/x' }\n",
        encoding="utf-8",
    )
    (repo / "uv.lock").write_text("", encoding="utf-8")

    s = _settings(
        tmp_path,
        data_dir=str(tmp_path),
        sandbox_data_mount=str(tmp_path),
        sandbox_proxy_url="",
    )

    prefix = sandbox._maybe_install_prefix("pytest -q", repo, s)
    assert prefix == "pytest -q"


def test_maybe_install_prefix_uv_sources_no_pyproject_noop(tmp_path):
    """No pyproject.toml → command unchanged regardless of uv.lock."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "uv.lock").write_text("", encoding="utf-8")

    s = _settings(
        tmp_path,
        data_dir=str(tmp_path),
        sandbox_data_mount=str(tmp_path),
        sandbox_proxy_url="http://sandbox-proxy:8888",
    )

    prefix = sandbox._maybe_install_prefix("pytest -q", repo, s)
    assert prefix == "pytest -q"


def test_extra_packages_integration_from_config_file(tmp_path, monkeypatch):
    """End-to-end: config file → parser → prefix builder → argv."""
    repo = tmp_path / "ticket"
    config_dir = repo / ".robotsix-mill"
    config_dir.mkdir(parents=True)
    (config_dir / "config.yaml").write_text(
        "extra_sandbox_packages: [colcon, pip:requests]\n", encoding="utf-8"
    )

    s = _settings(tmp_path, data_dir=str(tmp_path), sandbox_proxy_url="")
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    sandbox.run("pytest -q", repo_dir=repo, settings=s)

    cmd = seen["argv"][-1]
    assert "apt-get update" in cmd
    assert "colcon" in cmd
    # package cache on (default) → cached --target install, not per-call --user
    assert "pip install --quiet --disable-pip-version-check --target" in cmd
    assert "requests" in cmd
    assert cmd.endswith("pytest -q")


def test_pip_extras_install_once_into_shared_cache():
    """With a cache target, pip extras install ONCE behind a marker on the
    disk-backed cache volume (was: ``pip install --user`` into the tmpfs
    HOME on EVERY run_command — ~7 s per call live on 2026-08-29)."""
    prefix, needs_write = sandbox._build_extra_packages_prefix(
        ["pip:pytest-asyncio", "pip:pytest"], cache_target="/sbxcache"
    )
    assert needs_write is False
    assert "pip install --user" not in prefix
    assert '"/sbxcache/pip-extras/py${_mx_py}/' in prefix
    assert '[ ! -f "$_mx_t/.mill-installed" ]' in prefix
    assert '--target "$_mx_tmp" pytest pytest-asyncio' in prefix  # sorted
    assert 'mv -T "$_mx_tmp" "$_mx_t"' in prefix
    assert (
        'export PYTHONPATH="${PYTHONPATH:+$PYTHONPATH:}$_mx_t" PATH="$_mx_t/bin:$PATH"'
        in prefix
    )
    assert prefix.endswith("; ")
    # same package set in any order → same cache key
    again, _ = sandbox._build_extra_packages_prefix(
        ["pip:pytest", "pip:pytest-asyncio"], cache_target="/sbxcache"
    )
    assert again == prefix
    other, _ = sandbox._build_extra_packages_prefix(
        ["pip:pytest"], cache_target="/sbxcache"
    )
    assert other != prefix


def test_pip_extras_without_cache_keep_per_call_user_install():
    prefix, _ = sandbox._build_extra_packages_prefix(["pip:requests"])
    assert "pip install --user --quiet --disable-pip-version-check requests" in prefix
    assert "--target" not in prefix


def test_run_without_package_cache_uses_user_install(tmp_path, monkeypatch):
    s = _settings(
        tmp_path,
        data_dir=str(tmp_path),
        sandbox_proxy_url="",
        sandbox_package_cache="false",
    )
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(
        sandbox, "_repo_mount", lambda repo_dir, settings: ["--mount", "x"]
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.setattr(
        sandbox, "load_extra_sandbox_packages", lambda repo_dir: ["pip:requests"]
    )
    sandbox.run("true", repo_dir="/data/work/repo", settings=s)
    cmd = seen["argv"][-1]
    assert "pip install --user" in cmd
    assert "/sbxcache" not in cmd


# --- orphan sandbox reaper -------------------------------------------------
# Containers leaked by a mill crash/restart mid-run (their timeout is
# parent-process enforced; --rm only fires on exit) are reaped by
# reap_orphan_sandboxes. These tests mock the docker CLI (subprocess.run).


def _completed(argv, code=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(argv, code, stdout=stdout, stderr=stderr)


def test_reap_orphan_sandboxes_startup_removes_all(monkeypatch):
    """max_age_seconds=None (startup) removes every matching container
    without inspecting ages — anything present is an orphan from before
    this process began."""
    calls = []

    def fake_run(argv, **kw):
        calls.append(argv)
        if argv[:2] == ["docker", "ps"]:
            return _completed(
                argv, 0, stdout="abc123\tmill-sbx-aaa\ndef456\tmill-fetch-bbb\n"
            )
        if argv[:3] == ["docker", "rm", "-f"]:
            return _completed(argv, 0)
        raise AssertionError(f"unexpected argv {argv}")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    assert sandbox.reap_orphan_sandboxes() == 2
    assert not any(a[:2] == ["docker", "inspect"] for a in calls)
    removed = {a[3] for a in calls if a[:3] == ["docker", "rm", "-f"]}
    assert removed == {"abc123", "def456"}
    # The listing must use `docker ps -a` so Created/Exited restart-orphans
    # (invisible to a running-only `docker ps`) are swept at startup.
    ps_calls = [a for a in calls if a[:2] == ["docker", "ps"]]
    assert ps_calls
    assert "-a" in ps_calls[0]


def test_reap_orphan_sandboxes_age_gated(monkeypatch):
    """A positive threshold removes only containers older than it."""
    from datetime import datetime, timedelta

    now = datetime.now(UTC)
    starts = {
        "old1": (now - timedelta(hours=10)).isoformat().replace("+00:00", "Z"),
        "young1": (now - timedelta(seconds=30)).isoformat().replace("+00:00", "Z"),
    }
    removed = []

    def fake_run(argv, **kw):
        if argv[:2] == ["docker", "ps"]:
            return _completed(
                argv, 0, stdout="old1\tmill-sbx-old\nyoung1\tmill-sbx-young\n"
            )
        if argv[:2] == ["docker", "inspect"]:
            return _completed(argv, 0, stdout=starts[argv[-1]] + "\n")
        if argv[:3] == ["docker", "rm", "-f"]:
            removed.append(argv[3])
            return _completed(argv, 0)
        raise AssertionError(f"unexpected argv {argv}")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    assert sandbox.reap_orphan_sandboxes(max_age_seconds=3600) == 1
    assert removed == ["old1"]


def test_reap_orphan_sandboxes_no_candidates(monkeypatch):
    def fake_run(argv, **kw):
        if argv[:2] == ["docker", "ps"]:
            return _completed(argv, 0, stdout="")
        raise AssertionError(f"unexpected argv {argv}")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    assert sandbox.reap_orphan_sandboxes() == 0


def test_reap_orphan_sandboxes_best_effort_on_missing_docker(monkeypatch):
    """A missing/erroring docker CLI must never raise — startup and the
    poll loop both depend on this."""

    def fake_run(argv, **kw):
        raise FileNotFoundError("docker not found")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    assert sandbox.reap_orphan_sandboxes() == 0
    assert sandbox.reap_orphan_sandboxes(max_age_seconds=10) == 0


def test_parse_docker_started_at():
    dt = sandbox._parse_docker_started_at("2026-06-18T20:34:45.483641388Z")
    assert dt is not None
    assert dt.year == 2026
    assert dt.tzinfo is not None
    # zero value / blank / junk → None (treated as "leave it alone")
    assert sandbox._parse_docker_started_at("0001-01-01T00:00:00Z") is None
    assert sandbox._parse_docker_started_at("") is None
    assert sandbox._parse_docker_started_at("not-a-date") is None


# ---------------------------------------------------------------------------
# Deploy-mode helpers: ensure_sandbox_network / resolve_data_volume /
# the run() once-guard. All best-effort; gated on DOCKER_HOST at the
# call sites so the dev stack path is unchanged.
# ---------------------------------------------------------------------------


def test_ensure_sandbox_network_noop_without_proxy(tmp_path, monkeypatch):
    """No proxy configured → nothing to wire; returns True without docker."""
    s = _settings(tmp_path, sandbox_proxy_url="")

    def boom(*a, **k):
        raise AssertionError("docker must not be invoked when no proxy is set")

    monkeypatch.setattr(sandbox.subprocess, "run", boom)
    assert sandbox.ensure_sandbox_network(s) is True


def test_ensure_sandbox_network_creates_and_connects(tmp_path, monkeypatch):
    """Happy path: create the internal network then attach the proxy."""
    s = _settings(
        tmp_path,
        sandbox_proxy_url="http://sandbox-proxy:8888",
        sandbox_network="mill-sandbox-net",
    )
    calls = []

    def fake_run(argv, **kw):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    assert sandbox.ensure_sandbox_network(s) is True
    assert calls[0] == [
        "docker",
        "network",
        "create",
        "--internal",
        "mill-sandbox-net",
    ]
    assert calls[1] == [
        "docker",
        "network",
        "connect",
        "mill-sandbox-net",
        "sandbox-proxy",
    ]


def test_ensure_sandbox_network_idempotent_already_exists(tmp_path, monkeypatch):
    """Existing network + already-attached proxy are treated as success."""
    s = _settings(tmp_path, sandbox_proxy_url="http://sandbox-proxy:8888")

    def fake_run(argv, **kw):
        if argv[:3] == ["docker", "network", "create"]:
            return subprocess.CompletedProcess(
                argv, 1, stdout="", stderr="network mill-sandbox-net already exists"
            )
        return subprocess.CompletedProcess(
            argv,
            1,
            stdout="",
            stderr="endpoint with name sandbox-proxy already exists in network",
        )

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    assert sandbox.ensure_sandbox_network(s) is True


def test_ensure_sandbox_network_connect_failure_returns_false(tmp_path, monkeypatch):
    """A genuine connect failure (proxy not attached) returns False."""
    s = _settings(tmp_path, sandbox_proxy_url="http://sandbox-proxy:8888")

    def fake_run(argv, **kw):
        if argv[:3] == ["docker", "network", "create"]:
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(
            argv, 1, stdout="", stderr="No such container: sandbox-proxy"
        )

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    assert sandbox.ensure_sandbox_network(s) is False


def test_ensure_sandbox_network_never_raises(tmp_path, monkeypatch):
    """A Docker CLI OSError is swallowed and reported as False."""
    s = _settings(tmp_path, sandbox_proxy_url="http://sandbox-proxy:8888")

    def boom(*a, **k):
        raise OSError("docker missing")

    monkeypatch.setattr(sandbox.subprocess, "run", boom)
    assert sandbox.ensure_sandbox_network(s) is False


def test_resolve_data_volume_named_volume(tmp_path, monkeypatch):
    """A named-volume mount sets data_volume and clears sandbox_data_mount."""
    s = _settings(tmp_path, data_dir="/data", sandbox_data_mount="/old/path")
    mounts = (
        '[{"Type":"volume","Name":"mill-data","Destination":"/data"},'
        '{"Type":"bind","Source":"/etc/x","Destination":"/app/config"}]'
    )
    monkeypatch.setattr(sandbox.socket, "gethostname", lambda: "abc123")

    def fake_run(argv, **kw):
        return subprocess.CompletedProcess(argv, 0, stdout=mounts, stderr="")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    sandbox.resolve_data_volume(s)
    assert s.data_volume == "mill-data"
    assert s.sandbox_data_mount is None


def test_resolve_data_volume_bind_mount(tmp_path, monkeypatch):
    """A bind mount at data_dir sets sandbox_data_mount to the host source."""
    s = _settings(tmp_path, data_dir="/data")
    mounts = '[{"Type":"bind","Source":"/srv/mill/.data","Destination":"/data"}]'
    monkeypatch.setattr(sandbox.socket, "gethostname", lambda: "abc123")

    def fake_run(argv, **kw):
        return subprocess.CompletedProcess(argv, 0, stdout=mounts, stderr="")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    sandbox.resolve_data_volume(s)
    assert s.sandbox_data_mount == "/srv/mill/.data"


def test_resolve_data_volume_no_match_leaves_unchanged(tmp_path, monkeypatch):
    """No mount matching data_dir → settings untouched."""
    s = _settings(tmp_path, data_dir="/data", data_volume="mill_data")
    mounts = '[{"Type":"volume","Name":"other","Destination":"/somewhere-else"}]'
    monkeypatch.setattr(sandbox.socket, "gethostname", lambda: "abc123")

    def fake_run(argv, **kw):
        return subprocess.CompletedProcess(argv, 0, stdout=mounts, stderr="")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    sandbox.resolve_data_volume(s)
    assert s.data_volume == "mill_data"
    assert s.sandbox_data_mount is None


def test_resolve_data_volume_never_raises(tmp_path, monkeypatch):
    """A docker inspect failure is swallowed and leaves settings unchanged."""
    s = _settings(tmp_path, data_dir="/data", data_volume="mill_data")
    monkeypatch.setattr(sandbox.socket, "gethostname", lambda: "abc123")

    def boom(*a, **k):
        raise OSError("docker missing")

    monkeypatch.setattr(sandbox.subprocess, "run", boom)
    sandbox.resolve_data_volume(s)  # must not raise
    assert s.data_volume == "mill_data"


def test_run_skips_network_setup_in_dev_mode(tmp_path, monkeypatch):
    """Without DOCKER_HOST, run() never touches the egress network —
    the dev stack path is unchanged."""
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    called = {"n": 0}

    def spy(settings):
        called["n"] += 1
        return True

    monkeypatch.setattr(sandbox, "ensure_sandbox_network", spy)
    s = _settings(tmp_path, data_dir="/data", sandbox_proxy_url="http://p:8888")
    monkeypatch.setattr(
        sandbox, "_repo_mount", lambda repo_dir, settings: ["--mount", "x"]
    )
    monkeypatch.setattr(
        sandbox.subprocess,
        "run",
        lambda argv, **kw: subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b""),
    )
    sandbox.run("echo hi", repo_dir="/data/work/repo", settings=s)
    assert called["n"] == 0


def test_run_reattaches_network_on_every_spawn_in_deploy_mode(tmp_path, monkeypatch):
    """With DOCKER_HOST set and a proxy configured, run() re-establishes the
    egress network before EVERY spawn — a deploy can recreate the
    sandbox-proxy sibling (detaching it) at any time, so a once-per-process
    guard would leave all later sandboxes without egress (2026-07-05
    incident)."""
    monkeypatch.setenv("DOCKER_HOST", "tcp://mill-socket-proxy:2375")
    called = {"n": 0}

    def spy(settings):
        called["n"] += 1
        return True

    monkeypatch.setattr(sandbox, "ensure_sandbox_network", spy)
    s = _settings(tmp_path, data_dir="/data", sandbox_proxy_url="http://p:8888")
    monkeypatch.setattr(
        sandbox, "_repo_mount", lambda repo_dir, settings: ["--mount", "x"]
    )
    monkeypatch.setattr(
        sandbox.subprocess,
        "run",
        lambda argv, **kw: subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b""),
    )
    sandbox.run("echo hi", repo_dir="/data/work/repo", settings=s)
    assert called["n"] == 1
    sandbox.run("echo hi again", repo_dir="/data/work/repo", settings=s)
    assert called["n"] == 2


# ── sandbox_op_timeout ───────────────────────────────────────────────


def test_sandbox_op_timeout_default_300():
    """sandbox_op_timeout defaults to 300 seconds (per the stall-hardening spec)."""
    s = Settings()
    assert s.sandbox_op_timeout == 300


def test_sandbox_op_timeout_used_in_run(monkeypatch, tmp_path):
    """sandbox.run() uses sandbox_op_timeout (300s) for the subprocess timeout,
    not the legacy command_timeout (1800s)."""
    s = Settings()
    s.sandbox_op_timeout = 42  # distinctive value
    s.command_timeout = 1800  # legacy fallback

    captured_timeout = None

    def fake_run(argv, **kwargs):
        nonlocal captured_timeout
        captured_timeout = kwargs.get("timeout")
        # Return a success so we don't hit retry logic.
        # sandbox expects text=False (bytes stdout/stderr).
        return subprocess.CompletedProcess(argv, 0, stdout=b"ok", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)

    # Must patch _repo_mount to avoid real docker mounts
    monkeypatch.setattr(
        sandbox,
        "_repo_mount",
        lambda repo_dir, settings: ["-v", f"{repo_dir}:{repo_dir}"],
    )

    sandbox.run("echo hello", repo_dir=tmp_path, settings=s)

    assert captured_timeout == 42, (
        f"Expected sandbox_op_timeout=42, got {captured_timeout}"
    )


def test_sandbox_op_timeout_zero_falls_back_to_command_timeout(monkeypatch, tmp_path):
    """When sandbox_op_timeout is 0, sandbox.run() falls back to command_timeout."""
    s = Settings()
    s.sandbox_op_timeout = 0
    s.command_timeout = 99  # distinctive fallback value

    captured_timeout = None

    def fake_run(argv, **kwargs):
        nonlocal captured_timeout
        captured_timeout = kwargs.get("timeout")
        return subprocess.CompletedProcess(argv, 0, stdout=b"ok", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(
        sandbox,
        "_repo_mount",
        lambda repo_dir, settings: ["-v", f"{repo_dir}:{repo_dir}"],
    )

    sandbox.run("echo hello", repo_dir=tmp_path, settings=s)

    assert captured_timeout == 99, (
        f"Expected command_timeout=99, got {captured_timeout}"
    )


@pytest.mark.parametrize(
    "daemon_stderr",
    [
        # socket-proxy wait-stream timeout (pre-existing retry signature)
        b"docker: Error response from daemon: unexpected EOF",
        # container GC racing the spawn (this ticket's signature)
        b"docker: Error response from daemon: No such container: 3e7f1a2b9c0d",
    ],
)
def test_run_retries_transient_daemon_errors(tmp_path, monkeypatch, daemon_stderr):
    """A 125 docker run failure with a transient daemon signature (wait-stream
    EOF or 'No such container' container-GC) retries with a fresh spawn up to
    max_attempts instead of raising SandboxError — and cleans up the stale
    container before continuing, exactly like the pre-existing EOF branch."""
    s = _settings(
        tmp_path,
        data_dir="/data",
        data_volume="mill_data",
        sandbox_image="python:3.14-slim",
        sandbox_proxy_url="",
    )
    call_log = []

    def fake_run(argv, **kw):
        call_log.append(argv)
        if argv[:2] == ["docker", "run"]:
            n_run = sum(1 for a in call_log if a[:2] == ["docker", "run"])
            if n_run == 1:
                return subprocess.CompletedProcess(
                    argv, 125, stdout=b"", stderr=daemon_stderr
                )
            return subprocess.CompletedProcess(argv, 0, stdout=b"ok", stderr=b"")
        # docker rm -f cleanup attempts are best-effort no-ops here.
        return subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(
        sandbox,
        "_repo_mount",
        lambda repo_dir, settings: [
            "--mount",
            "type=volume,src=mill_data,dst=/data/work/repo,volume-subpath=work/repo",
        ],
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)

    rc, out = sandbox.run("pytest -q", repo_dir="/data/work/repo", settings=s)

    assert rc == 0
    assert out == "ok"
    # First spawn hit the transient daemon error; the retry succeeded.
    assert sum(1 for a in call_log if a[:2] == ["docker", "run"]) == 2
    # Cleanup-before-continue mirrors the unexpected EOF branch.
    assert sum(1 for a in call_log if a[:3] == ["docker", "rm", "-f"]) == 1


def test_run_raises_on_genuine_daemon_error_without_retry(tmp_path, monkeypatch):
    """A genuine 125 daemon failure (no transient signature) still raises
    SandboxError immediately — no retry churn for real errors."""
    s = _settings(
        tmp_path,
        data_dir="/data",
        data_volume="mill_data",
        sandbox_image="python:3.14-slim",
        sandbox_proxy_url="",
    )
    call_log = []

    def fake_run(argv, **kw):
        call_log.append(argv)
        return subprocess.CompletedProcess(
            argv,
            125,
            stdout=b"",
            stderr=b"docker: Error response from daemon: OCI runtime create failed",
        )

    monkeypatch.setattr(
        sandbox,
        "_repo_mount",
        lambda repo_dir, settings: [
            "--mount",
            "type=volume,src=mill_data,dst=/data/work/repo,volume-subpath=work/repo",
        ],
    )
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)

    with pytest.raises(sandbox.SandboxError):
        sandbox.run("pytest -q", repo_dir="/data/work/repo", settings=s)
    # Exactly one docker run — genuine daemon errors are not retried.
    assert sum(1 for a in call_log if a[:2] == ["docker", "run"]) == 1


# --- rc 137 (SIGKILL) diagnosis ------------------------------------------
#
# 137 == 128 + SIGKILL. `docker run --rm` already removed the container, so
# the daemon's event buffer (docker events --since <spawn>) is the only
# surviving evidence of WHY the command died. Diagnosis runs only on rc 137 —
# the happy path must never touch docker events.


def _rc137_settings(tmp_path):
    return _settings(
        tmp_path,
        data_dir="/data",
        data_volume="mill_data",
        sandbox_image="python:3.14-slim",
        sandbox_proxy_url="",
    )


def test_run_rc137_external_sigkill_appends_diagnosis(tmp_path, monkeypatch):
    """A docker run killed with SIGKILL from OUTSIDE the memory cgroup (the
    fleet monitor's second remover racing `--rm`, or the container GC) is
    reported as an external SIGKILL — not a bare 'failed with exit code 137'."""
    s = _rc137_settings(tmp_path)
    call_log = []

    def fake_run(argv, **kw):
        call_log.append(argv)
        if argv[:2] == ["docker", "run"]:
            return subprocess.CompletedProcess(argv, 137, stdout=b"", stderr=b"")
        # docker events: no oom event in the buffer → external kill.
        return subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.setattr(
        sandbox,
        "_repo_mount",
        lambda repo_dir, settings: [
            "--mount",
            "type=volume,src=mill_data,dst=/data/work/repo,volume-subpath=work/repo",
        ],
    )
    rc, out = sandbox.run("pytest -q", repo_dir="/data/work/repo", settings=s)

    assert rc == 137
    assert "killed: external SIGKILL (no OOM event)" in out
    # The diagnosis tailed the daemon event buffer for exactly this container,
    # from the spawn timestamp.
    events_calls = [a for a in call_log if a[:2] == ["docker", "events"]]
    assert len(events_calls) == 1
    events_argv = events_calls[0]
    assert events_argv[events_argv.index("--since") + 1]
    assert "--filter" in events_argv
    assert events_argv[events_argv.index("--filter") + 1].startswith(
        "container=mill-sbx-"
    )


def test_run_rc137_oom_event_reported_as_cgroup_oom(tmp_path, monkeypatch):
    """A sandbox the memory cgroup OOM-killed (daemon buffer shows
    `container oom`) is reported as a cgroup OOM — the sandbox hit its
    --memory cap."""
    s = _rc137_settings(tmp_path)
    events_out = (
        f"{datetime.now(UTC).isoformat()} container create abc123 "
        f"(image=python:3.14-slim, name=mill-sbx-deadbeef)\n"
        f"{datetime.now(UTC).isoformat()} container oom abc123 "
        f"(image=python:3.14-slim, name=mill-sbx-deadbeef)\n"
    )

    def fake_run(argv, **kw):
        if argv[:2] == ["docker", "run"]:
            return subprocess.CompletedProcess(argv, 137, stdout=b"", stderr=b"")
        return subprocess.CompletedProcess(
            argv, 0, stdout=events_out.encode(), stderr=b""
        )

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.setattr(
        sandbox,
        "_repo_mount",
        lambda repo_dir, settings: ["-v", f"{repo_dir}:{repo_dir}"],
    )
    rc, out = sandbox.run("pytest -q", repo_dir=tmp_path, settings=s)

    assert rc == 137
    # sandbox_memory default is "2g" → reported in the diagnosis.
    assert "killed: cgroup OOM (memory.max 2g)" in out


def test_run_rc137_keeps_command_output_and_appends_diagnosis(tmp_path, monkeypatch):
    """rc 137 with partial command output keeps it and appends the one-line
    diagnosis — the agent sees both the tail and the cause."""
    s = _rc137_settings(tmp_path)

    def fake_run(argv, **kw):
        if argv[:2] == ["docker", "run"]:
            return subprocess.CompletedProcess(
                argv, 137, stdout=b"partial output before kill\n", stderr=b""
            )
        return subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.setattr(
        sandbox,
        "_repo_mount",
        lambda repo_dir, settings: ["-v", f"{repo_dir}:{repo_dir}"],
    )
    rc, out = sandbox.run("pytest -q", repo_dir=tmp_path, settings=s)

    assert rc == 137
    assert out.startswith("partial output before kill\n")
    assert "killed: external SIGKILL (no OOM event)" in out


def test_run_happy_path_never_touches_docker_events(tmp_path, monkeypatch):
    """Diagnosis runs ONLY on rc 137 — a clean exit must not spawn a docker
    events call (no happy-path latency change)."""
    s = _rc137_settings(tmp_path)
    call_log = []

    def fake_run(argv, **kw):
        call_log.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout=b"ok", stderr=b"")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.setattr(
        sandbox,
        "_repo_mount",
        lambda repo_dir, settings: ["-v", f"{repo_dir}:{repo_dir}"],
    )
    rc, out = sandbox.run("pytest -q", repo_dir=tmp_path, settings=s)

    assert rc == 0
    assert out == "ok"
    assert all(a[:2] != ["docker", "events"] for a in call_log)


def test_run_rc137_docker_events_timeout_with_oom_tail(tmp_path, monkeypatch):
    """`docker events` streams forever, so the diagnosis subprocess times out
    on every rc-137 run — the TimeoutExpired branch is the NORMAL path, not
    an error path. The buffered tail (including the `container oom` event)
    must still classify as a cgroup OOM, not degrade to external SIGKILL."""
    s = _rc137_settings(tmp_path)
    events_out = (
        f"{datetime.now(UTC).isoformat()} container create abc123 "
        f"(image=python:3.14-slim, name=mill-sbx-deadbeef)\n"
        f"{datetime.now(UTC).isoformat()} container oom abc123 "
        f"(image=python:3.14-slim, name=mill-sbx-deadbeef)\n"
    )

    def fake_run(argv, **kw):
        if argv[:2] == ["docker", "run"]:
            return subprocess.CompletedProcess(argv, 137, stdout=b"", stderr=b"")
        # docker events never exits on its own: the 1 s window elapses and
        # subprocess raises TimeoutExpired with the buffered tail attached.
        raise subprocess.TimeoutExpired(
            cmd=argv, timeout=1.0, output=events_out.encode()
        )

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.setattr(
        sandbox,
        "_repo_mount",
        lambda repo_dir, settings: ["-v", f"{repo_dir}:{repo_dir}"],
    )
    rc, out = sandbox.run("pytest -q", repo_dir=tmp_path, settings=s)

    assert rc == 137
    assert "killed: cgroup OOM (memory.max 2g)" in out


def test_run_rc137_docker_events_timeout_no_tail_is_external(tmp_path, monkeypatch):
    """A timed-out `docker events` with empty/None buffered output (the
    daemon already dropped the events from its 256-entry buffer) has nothing
    to classify — degrade to external SIGKILL rather than guessing."""
    s = _rc137_settings(tmp_path)

    def fake_run(argv, **kw):
        if argv[:2] == ["docker", "run"]:
            return subprocess.CompletedProcess(argv, 137, stdout=b"", stderr=b"")
        raise subprocess.TimeoutExpired(cmd=argv, timeout=1.0, output=None)

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.setattr(
        sandbox,
        "_repo_mount",
        lambda repo_dir, settings: ["-v", f"{repo_dir}:{repo_dir}"],
    )
    rc, out = sandbox.run("pytest -q", repo_dir=tmp_path, settings=s)

    assert rc == 137
    assert "killed: external SIGKILL (no OOM event)" in out


def test_classify_killed_oom_event():
    from robotsix_mill.sandbox._lifecycle import _classify_killed

    events = (
        "2026-09-09T03:38:15.123456789Z container create abc123 "
        "(image=python:3.14-slim, name=mill-sbx-foo)\n"
        "2026-09-09T03:38:16.123456789Z container oom abc123 "
        "(image=python:3.14-slim, name=mill-sbx-foo)\n"
        "2026-09-09T03:38:16.200000000Z container kill abc123 (signal=9)\n"
    )
    assert _classify_killed(events, "2g") == "killed: cgroup OOM (memory.max 2g)"


def test_classify_killed_no_oom_external():
    from robotsix_mill.sandbox._lifecycle import _classify_killed

    events = "2026-09-09T03:38:16.200000000Z container die abc123 (reason=removal)\n"
    assert _classify_killed(events, "2g") == "killed: external SIGKILL (no OOM event)"


def test_classify_killed_empty_stream():
    from robotsix_mill.sandbox._lifecycle import _classify_killed

    assert _classify_killed("", "2g") == "killed: external SIGKILL (no OOM event)"


# --- Hard ceiling on live sandbox containers -------------------------------
#
# max_global_concurrency used to be applied only around the board consumer's
# process_ticket call, so periodic passes and the meta-agent spawned sandboxes
# outside it and the live count ran above the cap. The ceiling now lives in
# sandbox.run() itself; these tests pin that it is a real ceiling.


@pytest.fixture(autouse=True)
def _reset_sandbox_slots():
    """Drop the process-wide slot semaphore around every test so a cap
    from one test can't leak into the next."""
    sandbox._slot_pool = None
    sandbox._slot_cap = 0
    sandbox._light_slot_pool = None
    sandbox._light_slot_cap = 0
    yield
    sandbox._slot_pool = None
    sandbox._slot_cap = 0
    sandbox._light_slot_pool = None
    sandbox._light_slot_cap = 0


def _concurrency_probe(monkeypatch, tmp_path, cap, threads, run_impl=None):
    """Drive `threads` concurrent sandbox.run() calls with the cap set to
    `cap`; return the peak number seen inside the fake docker run."""
    s = _settings(tmp_path, max_global_concurrency=cap)
    live = 0
    peak = 0
    lock = threading.Lock()

    def fake_run(argv, **kwargs):
        nonlocal live, peak
        with lock:
            live += 1
            peak = max(peak, live)
        try:
            time.sleep(0.05)
            if run_impl is not None:
                return run_impl(argv)
            return subprocess.CompletedProcess(argv, 0, stdout=b"ok", stderr=b"")
        finally:
            with lock:
                live -= 1

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(
        sandbox,
        "_repo_mount",
        lambda repo_dir, settings: ["-v", f"{repo_dir}:{repo_dir}"],
    )

    def worker():
        try:
            sandbox.run("pytest -q", repo_dir=tmp_path, settings=s)
        except sandbox.SandboxError:
            pass

    ts = [threading.Thread(target=worker) for _ in range(threads)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=30)
    return peak


def test_live_sandboxes_never_exceed_cap(monkeypatch, tmp_path):
    peak = _concurrency_probe(monkeypatch, tmp_path, cap=3, threads=10)
    assert peak <= 3, f"cap=3 but {peak} sandboxes ran concurrently"
    # ...and the gate isn't accidentally serializing everything to 1.
    assert peak > 1


def test_cap_of_one_serializes_sandboxes(monkeypatch, tmp_path):
    peak = _concurrency_probe(monkeypatch, tmp_path, cap=1, threads=6)
    assert peak == 1


def test_slot_released_when_spawn_fails(monkeypatch, tmp_path):
    """A docker failure must not leak its slot — otherwise the ceiling
    ratchets down to zero and every later sandbox blocks."""

    def boom(argv):
        return subprocess.CompletedProcess(argv, 125, stdout=b"", stderr=b"nope")

    # All 6 raise SandboxError; if slots leaked, the later threads would
    # block until the slot timeout rather than reaching the fake at all.
    peak = _concurrency_probe(monkeypatch, tmp_path, cap=2, threads=6, run_impl=boom)
    assert peak > 0
    # The pool is back to full capacity: acquiring `cap` slots succeeds.
    pool = sandbox._slot_semaphore(2)
    assert pool.acquire(sandbox.DEFAULT_RANK, 1)
    assert pool.acquire(sandbox.DEFAULT_RANK, 1)
    pool.release()
    pool.release()


def test_no_slot_available_raises(monkeypatch, tmp_path):
    """Waiting forever would hang a worker thread; the wait is bounded."""
    s = _settings(tmp_path, max_global_concurrency=1, sandbox_slot_timeout=1)
    monkeypatch.setattr(
        sandbox,
        "_repo_mount",
        lambda repo_dir, settings: ["-v", f"{repo_dir}:{repo_dir}"],
    )
    # Occupy the only slot, then confirm the next caller fails instead of
    # blocking indefinitely.
    pool = sandbox._slot_semaphore(1)
    assert pool.acquire(sandbox.DEFAULT_RANK, 1)
    try:
        with pytest.raises(sandbox.SandboxError, match="no sandbox slot free"):
            sandbox.run("pytest -q", repo_dir=tmp_path, settings=s)
    finally:
        pool.release()


def test_light_lane_has_its_own_pool(monkeypatch, tmp_path):
    """Explore's read-only commands take a ``sandbox_light_slots`` slot, so a
    saturated heavy pool (implement test runs) no longer queues them —
    2026-09-07: 64 % of explore attempts killed at 90 s while their greps
    waited behind pytest (ticket 79a2)."""
    from robotsix_mill.sandbox._slots import sandbox_lane

    s = _settings(
        tmp_path,
        max_global_concurrency=1,
        sandbox_slot_timeout=1,
        sandbox_light_slots=1,
    )
    monkeypatch.setattr(
        sandbox,
        "_repo_mount",
        lambda repo_dir, settings: ["-v", f"{repo_dir}:{repo_dir}"],
    )
    spawned: list[list[str]] = []

    def fake_run(argv, **kwargs):
        spawned.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout=b"hit", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    heavy = sandbox._slot_semaphore(1)
    assert heavy.acquire(sandbox.DEFAULT_RANK, 1)  # implement holds the only heavy slot
    token = sandbox_lane.set("light")
    try:
        rc, out = sandbox.run("grep -rn foo src", repo_dir=tmp_path, settings=s)
    finally:
        sandbox_lane.reset(token)
        heavy.release()
    assert (rc, out) == (0, "hit")
    assert len(spawned) == 1
    # ...while the same command in the heavy lane still waits and fails.
    assert heavy.acquire(sandbox.DEFAULT_RANK, 1)
    try:
        with pytest.raises(sandbox.SandboxError, match="no sandbox slot free"):
            sandbox.run("grep -rn foo src", repo_dir=tmp_path, settings=s)
    finally:
        heavy.release()


def test_abandoned_caller_never_spawns(monkeypatch, tmp_path):
    """Once the caller's abandon Event is set (explore attempt cancelled by
    ``asyncio.wait_for``), the queued thread must not launch ``docker run``."""
    from robotsix_mill.sandbox._slots import sandbox_abandon

    s = _settings(tmp_path, max_global_concurrency=1, sandbox_slot_timeout=30)
    monkeypatch.setattr(
        sandbox,
        "_repo_mount",
        lambda repo_dir, settings: ["-v", f"{repo_dir}:{repo_dir}"],
    )
    spawned: list[list[str]] = []

    def fake_run(argv, **kwargs):
        spawned.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    heavy = sandbox._slot_semaphore(1)
    assert heavy.acquire(sandbox.DEFAULT_RANK, 1)
    ev = threading.Event()
    ev.set()
    token = sandbox_abandon.set(ev)
    try:
        with pytest.raises(sandbox.SandboxError, match="abandoned"):
            sandbox.run("grep -rn foo src", repo_dir=tmp_path, settings=s)
    finally:
        sandbox_abandon.reset(token)
        heavy.release()
    assert spawned == []


# --- Package cache lives on disk, not in the RAM-backed /tmp ---------------
#
# HOME=/tmp is a tmpfs charged to the sandbox's memory cgroup, so uv/pip
# caching the project's dependency tree there ate the memory limit (measured
# 625 MB of /tmp/.cache in one live sandbox).


def _argv_for(tmp_path, monkeypatch, **overrides):
    s = _settings(tmp_path, **overrides)
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout=b"ok", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(
        sandbox,
        "_repo_mount",
        lambda repo_dir, settings: ["-v", f"{repo_dir}:{repo_dir}"],
    )
    sandbox.run("pytest -q", repo_dir=tmp_path, settings=s)
    return seen["argv"]


def test_tmpfs_is_size_bounded(tmp_path, monkeypatch):
    """An unsized Docker tmpfs defaults to half the HOST's RAM, so /tmp could
    grow until the cgroup OOM-killed the command."""
    a = _argv_for(tmp_path, monkeypatch, sandbox_tmpfs_size="256m")
    tmpfs = [a[i + 1] for i, v in enumerate(a) if v == "--tmpfs"]
    assert any(t.startswith("/tmp:") and "size=256m" in t for t in tmpfs)


def test_package_cache_is_mounted_and_env_points_at_it(tmp_path, monkeypatch):
    a = _argv_for(tmp_path, monkeypatch, data_volume="mill_data")
    joined = " ".join(a)
    assert "/sbxcache" in joined
    env = [a[i + 1] for i, v in enumerate(a) if v == "-e"]
    assert "UV_CACHE_DIR=/sbxcache/uv" in env
    assert "PIP_CACHE_DIR=/sbxcache/pip" in env
    assert "XDG_CACHE_HOME=/sbxcache" in env
    # The cache must NOT be reachable as a whole-data-dir mount: the subpath
    # scoping is what keeps mill.db and other workspaces out of the sandbox.
    assert "volume-subpath=_sandbox_cache" in joined


def test_package_cache_can_be_disabled(tmp_path, monkeypatch):
    a = _argv_for(tmp_path, monkeypatch, sandbox_package_cache=False)
    assert "/sbxcache" not in " ".join(a)


def test_cache_mount_is_best_effort(tmp_path, monkeypatch):
    """A cache dir that can't be created costs memory, not a failed spawn."""

    def boom(*args, **kwargs):
        raise OSError("read-only")

    monkeypatch.setattr(Path, "mkdir", boom)
    s = _settings(tmp_path)
    assert sandbox._cache_mount(s) == []


def test_prune_skips_while_sandboxes_live(tmp_path, monkeypatch):
    """Deleting cache entries under a concurrent uv sync would fail that
    ticket's gate for no reason."""
    s = _settings(tmp_path, sandbox_package_cache_max_mb=0)
    cache = tmp_path / "_sandbox_cache"
    cache.mkdir()
    (cache / "blob").write_bytes(b"x" * 2048)

    # budget 0 disables pruning outright
    assert sandbox.prune_package_cache(s) == 0
    assert (cache / "blob").exists()

    s2 = _settings(tmp_path, sandbox_package_cache_max_mb=1)
    (cache / "big").write_bytes(b"x" * (2 * 1024 * 1024))
    monkeypatch.setattr(sandbox, "_list_sandbox_containers", lambda: [("id", "sbx")])
    assert sandbox.prune_package_cache(s2) == 0
    assert (cache / "big").exists()

    # ...and prunes once the box is idle
    monkeypatch.setattr(sandbox, "_list_sandbox_containers", list)
    assert sandbox.prune_package_cache(s2) > 0
    assert not (cache / "big").exists()
    assert cache.is_dir()


# --- CPU quota -------------------------------------------------------------
#
# Memory and PIDs were capped but CPU was not, so max_global_concurrency
# bounded the sandbox COUNT while host load stayed unbounded.


def test_cpu_quota_applied_when_set(tmp_path, monkeypatch):
    a = _argv_for(tmp_path, monkeypatch, sandbox_cpus=0.7)
    assert "--cpus" in a
    assert a[a.index("--cpus") + 1] == "0.7"


def test_cpu_quota_absent_when_zero(tmp_path, monkeypatch):
    """0 keeps the pre-existing unlimited behaviour."""
    a = _argv_for(tmp_path, monkeypatch, sandbox_cpus=0)
    assert "--cpus" not in a


def test_cpu_quota_is_plain_decimal(tmp_path, monkeypatch):
    """Docker rejects scientific notation, which repr() emits for small floats."""
    a = _argv_for(tmp_path, monkeypatch, sandbox_cpus=0.125)
    value = a[a.index("--cpus") + 1]
    assert "e" not in value.lower()
    assert value == "0.125"
    # Whole numbers stay clean too.
    a2 = _argv_for(tmp_path, monkeypatch, sandbox_cpus=2.0)
    assert a2[a2.index("--cpus") + 1] == "2"
