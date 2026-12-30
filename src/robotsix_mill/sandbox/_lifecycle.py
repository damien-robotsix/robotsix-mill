"""Container lifecycle management."""

from __future__ import annotations

import contextlib
import os
import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path

from ..config import Settings
from ._image import resolve_sandbox_image


def run(
    command: str,
    *,
    repo_dir: Path,
    settings: Settings,
    install_project: bool = True,
    sandbox_image: str | None = None,
) -> tuple[int, str]:
    """Timing-instrumented wrapper around :func:`_run_impl`.

    Records the total wall time of a sandbox spawn under the ``sandbox_run``
    phase and bumps the ``sandbox_spawns`` counter in the phase-timing
    accumulator.  Both are best-effort and lazy-imported so a timing failure
    can never affect sandbox execution; ``runtime.tracing`` does not import
    ``sandbox``, so there is no import cycle.  See :func:`_run_impl` for the
    full behaviour.
    """
    from time import monotonic

    _t0 = monotonic()
    try:
        return _run_impl(
            command,
            repo_dir=repo_dir,
            settings=settings,
            install_project=install_project,
            sandbox_image=sandbox_image,
        )
    finally:
        with contextlib.suppress(Exception):
            from robotsix_mill.runtime.tracing import (
                add_phase_time,
                bump_phase_counter,
            )

            add_phase_time("sandbox_run", monotonic() - _t0)
            bump_phase_counter("sandbox_spawns")


def _run_impl(
    command: str,
    *,
    repo_dir: Path,
    settings: Settings,
    install_project: bool = True,
    sandbox_image: str | None = None,
) -> tuple[int, str]:
    """Execute ``command`` against ``repo_dir`` in a disposable
    container. Returns ``(exit_code, combined_output)``. Raises
    :class:`SandboxError` on isolation-infrastructure failure.

    By default the repo's own dependencies are installed before
    *command* runs so that the workspace clone — not the image's frozen
    site-packages — is the imported tree.  Callers that must skip the
    install (e.g. ad-hoc commands in an environment with no egress
    proxy) can pass *install_project=False*.  See
    ``_maybe_install_prefix`` for how the install is made
    read-only-safe.
    """
    # Lazy imports to avoid circular dependency with __init__.py.
    from robotsix_mill.sandbox import (
        _CACHE_TARGET,
        SandboxError,
        _build_extra_packages_prefix,
        _cache_mount,
        _maybe_install_prefix,
        _node_pin_prefix,
        _repo_mount,
        _sandbox_slot,
        _truncate,
        _uv_pin_prefix,
        ensure_sandbox_network,
        load_extra_sandbox_packages,
        log,
    )

    # Callers (e.g. the merge stage) may pass a str. We also resolve to
    # an absolute path because Docker's `-w` rejects relative arguments
    # (see _repo_mount for the same reason).
    repo_dir = Path(repo_dir).resolve()
    # Deploy mode only (DOCKER_HOST points at central-deploy's socket-proxy):
    # central-deploy ignores the dev stack's `networks:` block, so the
    # internal egress network + proxy attachment must be established at
    # runtime. Runs before EVERY spawn (idempotent, two fast docker CLI
    # calls): a deploy can recreate the sandbox-proxy sibling at any time,
    # detaching it from the network — a once-per-process guard left all
    # subsequent sandboxes without egress until the mill itself restarted
    # (2026-07-05 incident: every test suite failed with pytest missing).
    # The dev stack (no DOCKER_HOST) skips it entirely and is unchanged.
    if os.environ.get("DOCKER_HOST") and settings.sandbox_proxy_url:
        ensure_sandbox_network(settings)
    # Load extra sandbox packages declared in the repo's config.
    extra_packages = load_extra_sandbox_packages(repo_dir)
    # Resolved early so pip extras can be installed ONCE into the shared,
    # disk-backed cache instead of per call into the container's tmpfs.
    cache_argv = _cache_mount(settings)
    extra_prefix, needs_write_access = _build_extra_packages_prefix(
        extra_packages, cache_target=_CACHE_TARGET if cache_argv else None
    )
    if extra_prefix:
        log.info("Installing extra sandbox packages: %s", extra_packages)
        if needs_write_access:
            log.info(
                "Dropping --read-only and adding tmpfs mounts for apt "
                "package installation"
            )
    name = f"mill-sbx-{uuid.uuid4().hex[:12]}"
    argv = [
        "docker",
        "run",
        "--rm",
        # Sandboxes must not inherit the image's HEALTHCHECK. sandbox_image is
        # routinely the mill image itself (that is what the deployed mill pins),
        # and mill's HEALTHCHECK curls its own API on localhost:8077 every 30s.
        # No mill server runs inside a sandbox, so it is ConnectionRefused
        # forever: Docker spawns a fresh CPython in every sandbox every 30s
        # purely to fail, and `docker ps` shows every sandbox as (unhealthy) —
        # actively misleading during triage, since the sandboxes are fine.
        # Observed 2026-08-25: five live sandboxes, FailingStreak up to 49.
        "--no-healthcheck",
        "--name",
        name,
        "--network",
        settings.sandbox_network if settings.sandbox_proxy_url else "none",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "--pids-limit",
        str(settings.sandbox_pids_limit),
        "--memory",
        settings.sandbox_memory,
        "--tmpfs",
        # Mount exec (Docker's default tmpfs options include noexec): pip
        # --user console scripts land under $HOME/.local/bin = /tmp/.local/bin
        # and must be executable. Keep nosuid/nodev hardening.
        #
        # size= matters: an unsized Docker tmpfs defaults to half of HOST RAM,
        # so /tmp could grow until it hit the container's memory cgroup and the
        # kernel OOM-killed the test process — a confusing "Killed" with no
        # explanation. Sized, an overflowing sandbox fails loudly with ENOSPC.
        f"/tmp:exec,rw,nosuid,nodev,size={settings.sandbox_tmpfs_size}",  # nosec B108 — /tmp here is a Docker tmpfs INSIDE the sandbox, not the host's
        "-e",
        "HOME=/tmp",  # nosec B108
        "-e",
        "GIT_TERMINAL_PROMPT=0",
        *_repo_mount(repo_dir, settings),
        "-w",
        str(repo_dir),
    ]
    # Bound CPU the way memory and PIDs already are. Without this the
    # concurrency cap bounds the sandbox COUNT while host load stays
    # unbounded — N sandboxes each take whatever their test command's
    # parallelism allows, which is what kept the safe cap so low.
    if settings.sandbox_cpus > 0:
        # Docker wants a plain decimal; repr() on a float can emit
        # scientific notation for very small values, which it rejects.
        argv += ["--cpus", f"{settings.sandbox_cpus:.3f}".rstrip("0").rstrip(".")]
    # Keep the package caches OUT of the RAM-backed /tmp (see _cache_mount).
    # XDG_CACHE_HOME covers uv's default location and most other tools;
    # UV_CACHE_DIR/PIP_CACHE_DIR are set explicitly so neither depends on it.
    if cache_argv:
        argv += cache_argv
        argv += [
            "-e",
            f"XDG_CACHE_HOME={_CACHE_TARGET}",
            "-e",
            f"UV_CACHE_DIR={_CACHE_TARGET}/uv",
            "-e",
            f"PIP_CACHE_DIR={_CACHE_TARGET}/pip",
        ]
    if needs_write_access:
        # apt must write to the root filesystem — drop --read-only and
        # add tmpfs mounts so apt state dirs don't dirty the overlay.
        argv += [
            "--tmpfs",
            "/var/cache/apt",
            "--tmpfs",
            "/var/lib/apt/lists",
            "--tmpfs",
            "/var/lib/dpkg",
        ]
    elif settings.sandbox_readonly:
        argv.append("--read-only")
    # When the mounted repo has a src/ layout, put its source first on
    # PYTHONPATH so the command runs against the MOUNTED code — not a
    # stale copy of the package baked into the sandbox image's
    # site-packages. Without this the in-sandbox test gate silently
    # validates the image's old code instead of the ticket's edits.
    if (repo_dir / "src").is_dir():
        argv += ["-e", "PYTHONPATH=src"]
    # Route HTTP/HTTPS through the egress proxy so only allowlisted
    # domains (PyPI, GitHub) are reachable from the sandbox.
    if settings.sandbox_proxy_url:
        proxy = settings.sandbox_proxy_url
        # Loopback must bypass the proxy: a repo's own test suite often spins
        # up a localhost HTTP server and connects to it (e.g. auto-mail's
        # tests/test_server.py). Without no_proxy those connections get routed
        # to the egress proxy and fail (the proxy filters non-allowlisted
        # hosts, and the suite's network guard flags the real connection).
        no_proxy = "localhost,127.0.0.1,::1"
        argv += [
            "-e",
            f"HTTP_PROXY={proxy}",
            "-e",
            f"HTTPS_PROXY={proxy}",
            "-e",
            f"http_proxy={proxy}",
            "-e",
            f"https_proxy={proxy}",
            "-e",
            f"NO_PROXY={no_proxy}",
            "-e",
            f"no_proxy={no_proxy}",
        ]
    # Optionally prefix a dependency install so the gate runs against the
    # repo's DECLARED deps, not just the image's frozen ones.
    # Extra packages are installed FIRST so they are available when the
    # project build runs (and when the user command executes).
    effective_command = extra_prefix + command
    if install_project:
        effective_command = _maybe_install_prefix(effective_command, repo_dir, settings)

    # Put the pip ``--user`` scripts dir on PATH so console-script entry
    # points (e.g. yamllint installed via extra_sandbox_packages) resolve.
    # pip installs them under ``$HOME/.local/bin`` = ``/tmp/.local/bin``
    # (HOME is fixed to /tmp above) — a dir NOT on the image's PATH, so
    # without this a gate calling such a script dies with rc=127. The
    # export must live inside the ``sh -lc`` string (docker ``-e`` does
    # no shell expansion) and be the FIRST statement so it is in effect
    # for the extra-package install, the project install, and the user
    # command alike.
    # The repo's pinned uv (required-version / .uv-version) goes first on
    # PATH right after, so the project install and the command both run it
    # instead of tripping uv's version check (see _uv_pin_prefix). The
    # repo's declared Node runtime (fnm-provisioned) follows, so npm gates
    # run the repo's Node major rather than the baked 20.x (see
    # _node_pin_prefix). A Python-only repo contributes "" for both.
    effective_command = (
        'export PATH="$HOME/.local/bin:/tmp/.local/bin:$PATH"; '
        + _uv_pin_prefix(repo_dir, settings, _CACHE_TARGET if cache_argv else None)
        + _node_pin_prefix(repo_dir, settings, _CACHE_TARGET if cache_argv else None)
        + effective_command
    )

    # Override the image ENTRYPOINT: images like robotsix/mill have one
    # (it starts the server) which would otherwise swallow our command.
    # Per-repo override (sandbox_image) wins; None falls back to the
    # fleet-wide settings.sandbox_image so existing callers are unchanged.
    # Pinned to the running mill's digest (or the tag freshly pulled) once
    # the worker has initialised the resolver — see sandbox/_image.py.
    image = resolve_sandbox_image(sandbox_image or settings.sandbox_image)
    argv += ["--entrypoint", "sh", image, "-lc", effective_command]

    # Per-op timeout: use the dedicated sandbox_op_timeout when set,
    # falling back to the legacy command_timeout (1800s).  A single
    # hung docker exec must fast-fail in ~5 min (default 300s) instead
    # of silently draining the stage budget for 30 min.
    op_timeout = (
        settings.sandbox_op_timeout
        if settings.sandbox_op_timeout > 0
        else settings.command_timeout
    )
    # Light-lane commands are orientation greps/finds/reads for the explore
    # scout, never test suites: cap them tighter so one runaway command
    # cannot hold a light slot for the full heavy budget.
    from robotsix_mill.sandbox._slots import current_lane

    if current_lane() == "light" and settings.sandbox_light_op_timeout > 0:
        op_timeout = min(op_timeout, settings.sandbox_light_op_timeout)
    max_attempts = 3
    # The slot is held across the retries on purpose: a retry re-spawns the
    # same container name, so releasing between attempts would let the live
    # count exceed the cap. It is taken as late as possible — argv building
    # and the extra-package probe above touch no containers.
    with _sandbox_slot(settings):
        for attempt in range(1, max_attempts + 1):
            # Recorded just before the spawn so the rc-137 diagnosis can tail
            # `docker events --since <spawn>` for this exact container.
            # RFC3339 with a Z suffix — the form the daemon itself emits in
            # events (Python's isoformat() would append +00:00 instead).
            spawn_ts = datetime.now(UTC).isoformat().replace("+00:00", "Z")
            try:
                r = subprocess.run(
                    argv,
                    capture_output=True,
                    text=False,
                    timeout=op_timeout,
                )
            except FileNotFoundError as e:
                raise SandboxError("docker CLI not found in the mill image") from e
            except subprocess.TimeoutExpired:
                # the `docker run` client was killed; force-remove the container
                subprocess.run(
                    ["docker", "rm", "-f", name], capture_output=True, text=False
                )
                return 124, f"command timed out after {op_timeout}s"

            stdout = r.stdout.decode("utf-8", errors="replace") if r.stdout else ""
            stderr = r.stderr.decode("utf-8", errors="replace") if r.stderr else ""
            # 125 == docker daemon/usage error (not the command's own exit code)
            if r.returncode == 125:
                eof_msg = stderr.strip()
                # Two transient daemon conditions are worth a retry with a
                # fresh spawn: "unexpected EOF" is a socket-proxy wait-stream
                # timeout, and "No such container: <64-hex>" is container GC
                # racing the spawn (the referenced container no longer
                # exists, likely GC'd across the block/resume cycle). Genuine
                # command/daemon failures still raise below.
                is_eof = "unexpected EOF" in eof_msg
                is_gc = "No such container" in eof_msg
                if attempt < max_attempts and (is_eof or is_gc):
                    if is_eof:
                        log.warning(
                            "sandbox spawn attempt %d/%d: docker wait stream EOF "
                            "(socket-proxy timeout likely); retrying...",
                            attempt,
                            max_attempts,
                        )
                    else:
                        log.warning(
                            "sandbox spawn attempt %d/%d: daemon reports "
                            "'No such container' (GC raced the spawn); "
                            "retrying...",
                            attempt,
                            max_attempts,
                        )
                    # Clean up any container that may have leaked (a no-op in
                    # the GC case — the container is already gone)
                    subprocess.run(
                        ["docker", "rm", "-f", name],
                        capture_output=True,
                        text=False,
                    )
                    continue
                raise SandboxError(f"docker run failed: {eof_msg[:300]}")
            if r.returncode == 137:
                # 137 == 128 + SIGKILL: the command was killed, not a normal
                # non-zero exit. With `--rm` the container is already gone, so
                # the daemon's event buffer (docker events --since <spawn>) is
                # the only surviving evidence of WHY it died. Distinguish the
                # memory cgroup OOM kill (a legit tool bug — the sandbox hit
                # its `--memory` cap) from an external SIGKILL (a reaper or
                # GC racing the spawn — infra, not the command).
                killed = _diagnose_killed(name, spawn_ts, settings.sandbox_memory)
                log.warning("sandbox container %s: %s", name, killed)
                out = _truncate(stdout + stderr)
                if out.strip():
                    return r.returncode, out + "\n" + killed
                return r.returncode, killed
            return r.returncode, _truncate(stdout + stderr)
    # Should not be reachable — the last attempt either returns or raises
    # above (non-125 → return; 125 non-retryable → raise; 125 retryable
    # signature on last attempt → raise).  Included as a safety net.
    raise SandboxError("docker run failed: transient daemon error after all retries")


# ── rc 137 diagnosis ──────────────────────────────────────────────────
#
# 137 == 128 + SIGKILL. `docker run --rm` auto-removes the container the
# moment its main process exits, so by the time the client returns there is
# nothing left to `docker inspect`. The daemon, however, keeps a bounded
# event buffer (last 256 events) that the removal itself shows up in — and
# for an OOM kill it carries an `oom` event followed by `kill (signal=9)`.
# Tailing `docker events --since <spawn-ts> --filter container=<name>` for
# ~1 s therefore tells us whether the kernel's memory cgroup killed it
# (a real tool bug — the sandbox hit its `--memory` cap) or something
# external SIGKILLed it (the fleet monitor's "second remover" racing `--rm`,
# the container GC — infra, not the command). The stream never ends on its
# own, so we read for a fixed window and kill it via the subprocess timeout.

#: How long we watch the daemon event stream after an rc-137 exit. Bounded:
#: the diagnosis must never materially extend the run's latency — the events
#: of interest (oom/kill/die) are emitted immediately around the exit.
_KILL_DIAGNOSIS_TIMEOUT = 1.0


def _classify_killed(events: str, memory_limit: str) -> str:
    """Classify an rc-137 kill from the ``docker events`` tail.

    *events* is the raw stdout of ``docker events --since … --filter
    container=…`` (daemon emits ``<rfc3339> <type> <action> <id> (k=v)``
    lines). Returns one of:

    - ``killed: cgroup OOM (memory.max <memory_limit>)`` — the container
      emitted an ``oom`` event (kernel memory-cgroup OOM killer fired).
    - ``killed: external SIGKILL (no OOM event)`` — no ``oom`` event, so
      something outside the kernel's memory cgroup sent SIGKILL (a reaper
      or GC racing the ``--rm`` auto-remove).
    """
    oom_event = any(
        line.strip().split()[1:3] == ["container", "oom"]
        for line in events.splitlines()
    )
    if oom_event:
        return f"killed: cgroup OOM (memory.max {memory_limit})"
    return "killed: external SIGKILL (no OOM event)"


def _diagnose_killed(name: str, since: str, memory_limit: str) -> str:
    """Best-effort rc-137 diagnosis for a killed sandbox.

    Returns the one-line classification (see :func:`_classify_killed`).
    Every failure here degrades to ``external SIGKILL`` — never raises and
    never blocks the run, so the happy path's latency is untouched (this is
    only ever called on rc 137).
    """
    try:
        events = subprocess.run(
            [
                "docker",
                "events",
                "--since",
                since,
                "--filter",
                f"container={name}",
            ],
            capture_output=True,
            text=False,
            timeout=_KILL_DIAGNOSIS_TIMEOUT,
        )
    except subprocess.TimeoutExpired as exc:
        # `docker events` streams forever, so this is the NORMAL path: the
        # 1 s window elapses before the daemon ever exits. The buffered tail
        # (including any `oom`/`kill` event for this container) is already in
        # `exc.output` — classify from it rather than dropping it as external.
        tail = exc.output or b""
        if tail:
            return _classify_killed(
                tail.decode("utf-8", errors="replace"), memory_limit
            )
        return "killed: external SIGKILL (no OOM event)"
    except OSError, subprocess.SubprocessError:
        return "killed: external SIGKILL (no OOM event)"
    if events.stdout:
        return _classify_killed(
            events.stdout.decode("utf-8", errors="replace"), memory_limit
        )
    # Empty stream: the daemon already dropped the events (its buffer is
    # only 256 events, saturated in a storm) or the container never
    # started. Most likely external — no OOM event to point at the
    # memory cgroup.
    return "killed: external SIGKILL (no OOM event)"
