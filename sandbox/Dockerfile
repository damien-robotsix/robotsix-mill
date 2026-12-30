# actionlint built from source with a patched Go toolchain: the upstream
# v1.17.0 release binaries are built with go1.27.1, whose stdlib carries
# HIGH CVEs (crypto/x509, crypto/tls, net/http) that fail the Trivy gate.
# Same pinned tag/commit CI runs; only the toolchain differs.
# GOTOOLCHAIN=local stops go.mod's `toolchain go1.27.1` line from
# downloading the vulnerable toolchain.
FROM golang:1.27.4-bookworm@sha256:fb7cceb528b47141eccd9b60bf3cbd27d5ef5f8cf5b7d338bec866da495b50dc AS actionlint-build
ARG ACTIONLINT_VERSION=1.17.0
ARG ACTIONLINT_COMMIT=08bb2c4f0d039744455b87aef1c647fb8b66d37b
ENV GOTOOLCHAIN=local CGO_ENABLED=0
WORKDIR /build
RUN git clone --depth 1 --branch "v${ACTIONLINT_VERSION}" https://github.com/kjanat/actionlint.git . \
    && test "$(git rev-parse HEAD)" = "${ACTIONLINT_COMMIT}" \
    && go build -trimpath -ldflags "-s -w" -o /out/actionlint ./cmd/actionlint \
    && /out/actionlint -version

FROM python:3.14-slim@sha256:c845af9399020c7e562969a13689e929074a10fd057acd1b1fad06a2fb068e97

# Install the uv Rust binary (pinned to match CI's version).
ARG UV_VERSION=0.8.15
ENV UV_CACHE_DIR=/tmp/.cache/uv

# UV_INSTALL_DIR pins uv into a world-readable system path ON $PATH.
# `docker build` runs as root, so the installer's default target is
# /root/.local/bin — but the sandbox is launched as a NON-root user
# (`--user $UID:$GID`, HOME=/tmp), and /root is mode 0700, so a binary
# left there is both off-PATH and unreadable at runtime ("uv: not
# found", which silently breaks `uv lock` / `uv sync` for every repo).
# Installing to /usr/local/bin (same trick as Chromium below) makes uv
# actually usable by the runtime user.
ENV UV_INSTALL_DIR=/usr/local/bin

# hadolint ignore=DL3008,DL4006
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates \
        nodejs=20.19.2+dfsg-1+deb13u3 \
        npm=9.2.0~ds1-3 \
    && curl -LsSf "https://astral.sh/uv/${UV_VERSION}/install.sh" | sh \
    && chmod a+rx /usr/local/bin/uv /usr/local/bin/uvx \
    && /usr/local/bin/uvx --version \
    && rm -rf /var/lib/apt/lists/*

# GitHub CLI (`gh`) for driving contribution workflows (push -> PR -> merge)
# from inside the sandbox. `gh` is not in Debian's default apt repos, so add
# the official GitHub CLI apt source first. `docker build` has full host
# network (the runtime egress proxy does not apply at build time, as with the
# Playwright/Chromium layer below), so fetching the keyring here is fine.
# `curl` is already installed in the first RUN layer above.
# hadolint ignore=DL3008,DL4006
RUN curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
      -o /usr/share/keyrings/githubcli-archive-keyring.gpg \
    && chmod go+r /usr/share/keyrings/githubcli-archive-keyring.gpg \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
      > /etc/apt/sources.list.d/github-cli.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends gh \
    && rm -rf /var/lib/apt/lists/*

# Playwright + headless Chromium for the browser-level board smoke gate
# (scripts/board_browser_check.py). The runtime egress proxy
# (sandbox/proxy/filter) blocks Playwright's browser-download CDN, so
# Chromium MUST be baked in at build time — `docker build` has full host
# network. `--with-deps` also pulls the apt libraries Chromium needs.
#
# Image-size impact: Chromium + its shared libraries add roughly ~300 MB
# to the sandbox image. That is under the ~500 MB threshold, so the
# browser is baked into this single dedicated image — no opt-in variant
# is needed (see docs/config/configuration.md, sandbox.image entry).
#
# PLAYWRIGHT_BROWSERS_PATH pins the browser cache to a fixed, world-
# readable system path OUTSIDE any user $HOME. `playwright install` runs
# as root here and writes Chromium into /ms-playwright; the image ENV
# survives `docker run`, and sandbox.py launches the container with
# `--user $UID:$GID` + `HOME=/tmp` WITHOUT overriding
# PLAYWRIGHT_BROWSERS_PATH, so the non-root runtime user reads the same
# baked browser. `chmod -R a+rX` makes the install tree readable and
# traversable by that non-root user (the egress proxy blocks the
# Playwright download CDN, so no runtime download is possible).
ARG PLAYWRIGHT_VERSION=1.55.0
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
# hadolint ignore=DL3013
RUN pip install --no-cache-dir "playwright==${PLAYWRIGHT_VERSION}" \
    && playwright install --with-deps chromium \
    && chmod -R a+rX /ms-playwright

# Test-gate tooling for every board whose test_command is `pytest …`.
# The per-run `pip install --user .` only provides each repo's RUNTIME
# deps (dev extras / PEP 735 dependency-groups never reach the sandbox),
# so the gate binaries must be baked into the image. Keep this list to
# the universal gate surface; repo-specific needs go through
# extra_sandbox_packages in each repo's .robotsix-mill/config.yaml.
# hadolint ignore=DL3013
RUN pip install --no-cache-dir pytest pytest-asyncio pytest-cov

# Workflow-lint gate tooling: the same actionlint + `zizmor
# --persona=pedantic .github/workflows/` pair the shared lint-workflows.yml
# runs in CI, so an implement that edits .github/workflows/** can lint it
# before review instead of paying a ci_fix round. Both are pinned to exactly
# what CI runs: zizmor to the version lint-workflows.yml installs, actionlint
# to the release reviewdog/action-actionlint v1.79.1 bundles (the kjanat
# fork, v1.17.0), built from source in the actionlint-build stage above
# (pinned tag + commit check). Binaries land in /usr/local/bin (on PATH,
# world-readable) for the non-root runtime user, as with uv above.
ARG ZIZMOR_VERSION=1.31.1
# hadolint ignore=DL3013
RUN pip install --no-cache-dir "zizmor==${ZIZMOR_VERSION}" \
    && zizmor --version
COPY --from=actionlint-build /out/actionlint /usr/local/bin/actionlint
RUN actionlint -version

# Dart SDK so the implement agent can run `dart format` (and other Dart
# tooling) and commit reformatted files itself — no operator handoff.
# Like Chromium and `gh`, the SDK is baked in at build time because the
# runtime egress proxy (sandbox/proxy/filter) blocks storage.googleapis.com
# / dl.google.com / pub.dev, so a runtime download would fail. `docker
# build` has full host network, so fetching the pinned archive here is fine.
#
# `dart format` is a pure local formatter and does not need pub.dev at
# runtime, so no egress-allowlist change is required for this capability.
#
# The SDK zip extracts a `dart-sdk/` tree; `dart` is symlinked into
# /usr/local/bin (world-readable, off-PATH for the NON-root runtime user
# `--user $UID:$GID`, HOME=/tmp) — the same install-location trick used
# for uv and Chromium above. Multi-arch handled like the Docker CLI layer.
#
# Image-size impact: the Dart SDK adds roughly ~250 MB to the sandbox
# image, on top of Chromium's ~300 MB. Dart is a hard requirement for the
# Dart/Flutter boards, so it is baked into this single dedicated image
# (no opt-in variant).
ARG DART_VERSION=3.13.3
# hadolint ignore=DL3008
RUN ARCH="$(dpkg --print-architecture)" \
    && case "$ARCH" in \
         amd64) DARCH=x64 ;; \
         arm64) DARCH=arm64 ;; \
         *) echo "unsupported architecture for Dart SDK: $ARCH" >&2; exit 1 ;; \
       esac \
    && curl -fsSL "https://storage.googleapis.com/dart-archive/channels/stable/release/${DART_VERSION}/sdk/dartsdk-linux-${DARCH}-release.zip" \
        -o /tmp/dartsdk.zip \
    && python -m zipfile -e /tmp/dartsdk.zip /usr/local/lib/dart \
    && ln -sf /usr/local/lib/dart/dart-sdk/bin/dart /usr/local/bin/dart \
    && chmod -R a+rX /usr/local/lib/dart \
    # python -m zipfile drops the zip's unix mode bits, so every extracted
    # file lands 0644 and `a+rX` (capital X) has no exec bit to propagate:
    # the image build died with "/usr/local/bin/dart: Permission denied"
    # (Release run 34193343315, 2026-09-08). Grant exec on the SDK's
    # executables explicitly.
    && chmod -R a+rx /usr/local/lib/dart/dart-sdk/bin \
    && rm /tmp/dartsdk.zip \
    && /usr/local/bin/dart --version

# fnm (Fast Node Manager, github.com/Schniz/fnm — a single static Rust
# binary, MIT) so the implement/ci_fix agent can self-provision the Node
# major its repo DECLARES (`.nvmrc` / engines) instead of being stuck on
# the baked Node 20.19.2 — repos whose real toolchain is a newer major
# (e.g. `robotsix-ui` with `.nvmrc` = 22 and `undici` requiring
# `>=22.19`) otherwise can't run `npm ci`/`npm test`/`npm run build`
# in-sandbox. `fnm install` downloads prebuilt Node tarballs from
# nodejs.org/dist at RUNTIME through the egress proxy (now allowlisted in
# sandbox/proxy/filter), so only this single binary needs baking in here.
# `docker build` has full host network, so fetching the pinned release and
# verifying its SHA256 at build time is fine (same pattern as the Dart SDK
# layer above). The binary lands world-readable/executable at
# /usr/local/bin for the non-root runtime user.
#
# Multi-arch: fnm ships `fnm-linux.zip` (x86_64) and `fnm-arm64.zip`
# (aarch64), dispatched on the build arch like the Dart SDK layer.
#
# Image-size impact: ~2 MB (one static binary) — negligible.
ARG FNM_VERSION=1.39.0
# hadolint ignore=DL3008,DL4006
RUN ARCH="$(dpkg --print-architecture)" \
    && case "$ARCH" in \
         amd64) FNM_URL="https://github.com/Schniz/fnm/releases/download/v${FNM_VERSION}/fnm-linux.zip"; FNM_SHA256="7807664f39d39fc518da1c35ba0181e4b3267603c4b1dedeb4b5fc6ae440a224" ;; \
         arm64) FNM_URL="https://github.com/Schniz/fnm/releases/download/v${FNM_VERSION}/fnm-arm64.zip"; FNM_SHA256="4eaff58b2c5bf30d0934027572dd0b5bbb60d2a1af309230b53662d4b1d45599" ;; \
         *) echo "unsupported architecture for fnm: $ARCH" >&2; exit 1 ;; \
       esac \
    && curl -fsSL "$FNM_URL" -o /tmp/fnm.zip \
    && echo "$FNM_SHA256  /tmp/fnm.zip" | sha256sum -c - \
    && mkdir -p /tmp/fnm-out \
    && python -m zipfile -e /tmp/fnm.zip /tmp/fnm-out \
    # python -m zipfile drops the zip's unix mode bits (0644), so install
    # with an explicit 0755 to grant exec on the extracted `fnm` binary.
    && install -m 0755 /tmp/fnm-out/fnm /usr/local/bin/fnm \
    && rm -rf /tmp/fnm.zip /tmp/fnm-out \
    && fnm --version
