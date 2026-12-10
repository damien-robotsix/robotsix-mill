"""Tests for the run-health runner — deterministic cross-board digest,
recurring-failure grouping, read-only registry access, draft dedup, and
agent-failure resilience."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from robotsix_mill.agents.runners import run_health_runner as rhr
from robotsix_mill.config import Settings
from robotsix_mill.core.models import SourceKind


def _settings(tmp_path, **kw):
    kw.setdefault("data_dir", str(tmp_path))
    kw.setdefault("run_health_window_hours", 168)
    return Settings(**kw)


def _write_runs(tmp_path, board_id, entries):
    board_dir = tmp_path / board_id
    board_dir.mkdir(parents=True, exist_ok=True)
    path = board_dir / "runs.json"
    path.write_text(json.dumps(entries))
    return path


def _one_repo(monkeypatch, board_id="robotsix-mill"):
    monkeypatch.setattr(
        rhr,
        "get_repos_config",
        lambda: SimpleNamespace(repos={board_id: SimpleNamespace(board_id=board_id)}),
    )


# --- Phase-1 digest: flagging + exclusions ---------------------------------


def test_digest_flags_failures_and_excludes_healthy(tmp_path, monkeypatch):
    s = _settings(tmp_path)
    now = datetime.now(UTC)
    recent = (now - timedelta(hours=1)).isoformat()
    old = (now - timedelta(hours=200)).isoformat()
    entries = [
        # ERROR run -> flagged
        {
            "id": "1",
            "kind": "bc_check",
            "started_at": recent,
            "status": "error",
            "error": "YAML parse error in config/config.yaml",
            "summary": "",
        },
        # OK but degraded summary -> flagged
        {
            "id": "2",
            "kind": "data_dir_gc",
            "started_at": recent,
            "status": "ok",
            "summary": "No findings — 0 drafts",
        },
        # Healthy OK run -> excluded
        {
            "id": "3",
            "kind": "audit",
            "started_at": recent,
            "status": "ok",
            "summary": "Created 3 drafts: t1, t2, t3",
        },
        # Running run -> excluded (in-flight)
        {
            "id": "4",
            "kind": "survey",
            "started_at": recent,
            "status": "running",
            "summary": "",
        },
        # Error but OUT of window -> excluded
        {
            "id": "5",
            "kind": "module_curator",
            "started_at": old,
            "status": "error",
            "error": "some stale failure long ago",
        },
    ]
    _write_runs(tmp_path, "robotsix-mill", entries)
    _one_repo(monkeypatch)

    digest = rhr._build_run_health_digest(s)
    assert "bc_check" in digest  # error flagged
    assert "data_dir_gc" in digest  # degraded ok flagged
    # healthy 'audit' excluded — strip the 'data_dir_gc' token first so its
    # 'audit' substring doesn't false-match.
    assert "audit" not in digest.replace("data_dir_gc", "")
    assert "survey" not in digest  # running excluded
    assert "stale failure" not in digest  # out-of-window excluded


def test_recurring_failures_collapse_into_one_group(tmp_path, monkeypatch):
    """Two occurrences sharing (kind, normalized signature) collapse into ONE
    candidate group with count >= 2 — transient path/id specifics differ."""
    s = _settings(tmp_path)
    now = datetime.now(UTC)
    t1 = (now - timedelta(hours=1)).isoformat()
    t2 = (now - timedelta(hours=2)).isoformat()
    entries = [
        {
            "id": "1",
            "kind": "bc_check",
            "started_at": t1,
            "status": "error",
            "error": "YAML parse error in /tmp/clone-abc123/config/config.yaml could not find expected :",
        },
        {
            "id": "2",
            "kind": "bc_check",
            "started_at": t2,
            "status": "error",
            "error": "YAML parse error in /tmp/clone-def456/config/config.yaml could not find expected :",
        },
    ]
    _write_runs(tmp_path, "robotsix-mill", entries)
    _one_repo(monkeypatch)

    cands = rhr._collect_candidates(s)
    assert len(cands) == 1
    assert cands[0].count == 2
    assert cands[0].kind == "bc_check"


def test_restart_interrupted_runs_are_not_candidates(tmp_path, monkeypatch):
    """A run the process restart killed mid-flight is stamped
    RESTART_INTERRUPTED_ERROR — a deploy artifact, not a pass defect. It
    must NOT surface as a run-health candidate, else a restart re-arms an
    'interrupted by process restart' ticket on every deploy."""
    from robotsix_mill.runtime.run_registry import RESTART_INTERRUPTED_ERROR

    s = _settings(tmp_path)
    now = datetime.now(UTC)
    recent = (now - timedelta(hours=1)).isoformat()
    entries = [
        # Interrupted-by-restart run -> must be skipped.
        {
            "id": "1",
            "kind": "bespoke:component_security_audit",
            "started_at": recent,
            "status": "error",
            "error": RESTART_INTERRUPTED_ERROR,
            "summary": "",
        },
        # Genuine defect -> still flagged.
        {
            "id": "2",
            "kind": "bc_check",
            "started_at": recent,
            "status": "error",
            "error": "real defect: YAML parse error",
            "summary": "",
        },
    ]
    _write_runs(tmp_path, "robotsix-mill", entries)
    _one_repo(monkeypatch)

    cands = rhr._collect_candidates(s)
    assert len(cands) == 1
    assert cands[0].kind == "bc_check"
    assert "restart" not in cands[0].signature


def test_reading_registries_is_read_only(tmp_path, monkeypatch):
    """Building the digest must NOT rewrite any runs.json — in particular a
    'running' entry is not reconciled to 'error' (which a second RunRegistry
    would do)."""
    s = _settings(tmp_path)
    now = datetime.now(UTC)
    recent = (now - timedelta(hours=1)).isoformat()
    entries = [
        {
            "id": "1",
            "kind": "survey",
            "started_at": recent,
            "status": "running",
            "summary": "",
        },
        {
            "id": "2",
            "kind": "bc_check",
            "started_at": recent,
            "status": "error",
            "error": "boom",
        },
    ]
    path = _write_runs(tmp_path, "robotsix-mill", entries)
    original = path.read_text()
    _one_repo(monkeypatch)

    rhr._build_run_health_digest(s)

    assert path.read_text() == original  # byte-for-byte unchanged
    data = json.loads(path.read_text())
    assert data[0]["status"] == "running"  # NOT reconciled to error


def test_missing_or_corrupt_registry_is_empty(tmp_path, monkeypatch):
    s = _settings(tmp_path)
    # No runs.json written for this board at all.
    _one_repo(monkeypatch)
    digest = rhr._build_run_health_digest(s)
    assert "no failed or degraded runs in the window" in digest


# --- draft filing + dedup --------------------------------------------------


class _FakeService:
    def __init__(self):
        self.created = []
        self._recent = []
        self._bodies = {}

    def recent_proposals_for(self, source, limit=100):
        return self._recent

    def workspace(self, ticket):
        body = self._bodies.get(ticket.id, "")
        return SimpleNamespace(read_description=lambda: body)

    def create(self, *, title, description, source, origin_session):
        t = SimpleNamespace(
            id=f"id-{len(self.created)}", title=title, description=description
        )
        self.created.append(t)
        return t


def test_file_drafts_marker_and_dedup(monkeypatch):
    s = Settings(data_dir="/tmp/rh-test")
    svc = _FakeService()
    # An existing open run-health ticket: title + embedded gap-id marker.
    svc._recent = [
        SimpleNamespace(id="old-1", title="run-health: bc_check parse error")
    ]
    svc._bodies = {"old-1": "body\n\n<!-- run-health-gap-id: bc_parse -->"}
    monkeypatch.setattr(rhr, "TicketService", lambda settings, board_id: svc)

    result = rhr.RunHealthResult(
        draft_titles=[
            "run-health: bc_check parse error",  # dup title -> skip
            "run-health: cost_recon fetch skipped",  # dup gap-id -> skip
            "run-health: brand new failure",  # new -> filed
        ],
        draft_bodies=["b1", "b2", "b3"],
        gap_ids=["g_new1", "bc_parse", "g_new3"],
    )
    created = rhr._file_drafts(result, s, "sess-1", "robotsix-mill")
    assert len(created) == 1
    assert svc.created[0].title == "run-health: brand new failure"
    # The gap-id marker is embedded in the body for later dedup.
    assert "<!-- run-health-gap-id: g_new3 -->" in svc.created[0].description


def test_file_drafts_refiles_gap_of_closed_ticket(monkeypatch):
    """A closed original's gap-id/title must not suppress a recurrence."""
    from robotsix_mill.core.states import State

    s = Settings(data_dir="/tmp/rh-test")
    svc = _FakeService()
    svc._recent = [
        SimpleNamespace(
            id="old-closed", title="run-health: repo desc", state=State.CLOSED
        ),
        SimpleNamespace(id="old-open", title="run-health: other", state=State.DRAFT),
    ]
    svc._bodies = {
        "old-closed": "b\n\n<!-- run-health-gap-id: repo_desc -->",
        "old-open": "b\n\n<!-- run-health-gap-id: other -->",
    }
    monkeypatch.setattr(rhr, "TicketService", lambda settings, board_id: svc)

    result = rhr.RunHealthResult(
        draft_titles=["run-health: repo desc", "run-health: other again"],
        draft_bodies=["b1", "b2"],
        gap_ids=["repo_desc", "other"],
    )
    created = rhr._file_drafts(result, s, "sess-1", "robotsix-mill")
    assert [c["title"] for c in created] == ["run-health: repo desc"]


def test_file_drafts_suppresses_operator_owned_after_closure(monkeypatch):
    """An operator-owned external failure (forge token scope / stored
    credential) is NOT re-filed per board or after its ticket closes — a
    single stable operator-owned ticket is kept instead of a fresh
    refine->implement->retrospect no-diff cycle."""
    from robotsix_mill.core.states import State

    s = Settings(data_dir="/tmp/rh-test")
    svc = _FakeService()
    svc._recent = [
        SimpleNamespace(
            id="old-closed",
            title="run-health: repo_description_sync update failed",
            state=State.CLOSED,
        )
    ]
    svc._bodies = {
        "old-closed": (
            "repo_description_sync ... update failed (API returned False — "
            "see forge log)\n\n"
            "<!-- run-health-gap-id: repo_description_sync_forge_api_false -->"
        )
    }
    monkeypatch.setattr(rhr, "TicketService", lambda settings, board_id: svc)

    result = rhr.RunHealthResult(
        draft_titles=["run-health: repo_description_sync update failed"],
        draft_bodies=["repo_description_sync ... update failed (API returned False)"],
        gap_ids=["repo_description_sync_forge_api_false"],
    )
    created = rhr._file_drafts(result, s, "sess-1", "robotsix-mill")
    assert created == []


def test_file_drafts_filed_operator_owned_once_then_suppressed(monkeypatch):
    """A never-filed operator-owned failure is filed once; once a ticket for
    the stable gap-id exists (any state), the same signature is suppressed."""
    from robotsix_mill.core.states import State

    s = Settings(data_dir="/tmp/rh-test")
    svc = _FakeService()
    monkeypatch.setattr(rhr, "TicketService", lambda settings, board_id: svc)

    result = rhr.RunHealthResult(
        draft_titles=["run-health: claude stored credential expired"],
        draft_bodies=["stored credential is expired or rejected (claude)"],
        gap_ids=["config_sync_claude_credential_expired"],
    )
    created = rhr._file_drafts(result, s, "sess-1", "robotsix-mill")
    assert [c["title"] for c in created] == [
        "run-health: claude stored credential expired"
    ]

    # Simulate the filed ticket having since closed; a recurrence must NOT
    # spawn a fresh refine->implement->retrospect ticket.
    svc._recent = [
        SimpleNamespace(
            id="filed-1",
            title="run-health: claude stored credential expired",
            state=State.CLOSED,
        )
    ]
    svc._bodies = {
        "filed-1": (
            "stored credential is expired or rejected\n\n"
            "<!-- run-health-gap-id: config_sync_claude_credential_expired -->"
        )
    }
    created = rhr._file_drafts(result, s, "sess-1", "robotsix-mill")
    assert created == []


def test_pass_passes_board_id_to_agent(monkeypatch):
    """The agent is built with the target board so list_recent_tickets works."""
    s = Settings(data_dir="/tmp/rh-test", run_health_target_repo_id="robotsix-mill")
    monkeypatch.setattr(rhr, "Settings", lambda: s)
    monkeypatch.setattr(rhr, "_build_run_health_digest", lambda settings: "<digest/>")
    monkeypatch.setattr(rhr, "load_memory", lambda path: "")
    monkeypatch.setattr(rhr, "_gather_recent_proposals", lambda settings, board_id: "")
    monkeypatch.setattr(rhr, "get_repos_config", lambda: SimpleNamespace(repos={}))
    monkeypatch.setattr(rhr, "persist_memory", lambda *a, **k: None)
    monkeypatch.setattr(rhr, "_file_drafts", lambda *a, **k: [])
    seen = {}

    def _agent(**kwargs):
        seen.update(kwargs)
        return rhr.RunHealthResult()

    monkeypatch.setattr(rhr, "run_run_health_agent", _agent)
    rhr.run_run_health_pass("sess-1")
    assert seen["board_id"] == "robotsix-mill"


# --- agent-failure resilience ----------------------------------------------


def test_agent_failure_returns_empty_result(monkeypatch):
    """run_run_health_pass does not propagate an exception from the agent; it
    returns an empty result with the incoming memory unchanged."""
    s = Settings(data_dir="/tmp/rh-test")

    monkeypatch.setattr(rhr, "Settings", lambda: s)
    monkeypatch.setattr(rhr, "_build_run_health_digest", lambda settings: "<digest/>")
    monkeypatch.setattr(rhr, "load_memory", lambda path: "PRE-PASS LEDGER")
    monkeypatch.setattr(rhr, "_gather_recent_proposals", lambda settings, board_id: "")
    monkeypatch.setattr(rhr, "get_repos_config", lambda: SimpleNamespace(repos={}))
    monkeypatch.setattr(rhr, "persist_memory", lambda *a, **k: None)

    def _boom(**kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(rhr, "run_run_health_agent", _boom)

    result = rhr.run_run_health_pass("sess-1")
    assert result.drafts_created == []
    assert result.updated_memory == "PRE-PASS LEDGER"
    assert result.session_id == "sess-1"


def test_source_kind_run_health_exists():
    assert SourceKind.RUN_HEALTH == "run-health"
