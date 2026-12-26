"""Grading tests for Harbor task #17277 (物流调度 · 可观测性建设)."""
from __future__ import annotations

import importlib
import json
import os
import random
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

TASK_ROOT = Path(__file__).resolve().parents[1]
WORKDIR = Path(os.environ.get("HARBOR_WORKDIR", TASK_ROOT / "solution")).resolve()
if str(WORKDIR) not in sys.path:
    sys.path.insert(0, str(WORKDIR))

ob: Any = importlib.import_module("app.dispatch_observability")

TELEMETRY_FIELDS = (
    "milestone_id", "timestamp", "started_at", "finished_at",
    "wait_ms", "tokens_in", "tokens_out", "agent_turns",
)


# -- package-level checks (AC1 / AC3 / AC4 / AC5 / AC6) ----------------------
def test_task_yaml_and_layout() -> None:
    meta = yaml.safe_load((TASK_ROOT / "task.yaml").read_text(encoding="utf-8"))
    assert meta["format"] == "harbor"
    assert str(meta["id"]) == "17277"
    for rel in ("instruction.md", "milestones.json", "solution/solve.sh",
                "tests/test_outputs.py", "scripts/run.sh", "docs/SOURCES.md",
                "docs/reproduce.md", "docs/design.md", "docs/milestones.md",
                "docs/audit_record.json", "docs/mutation_report.json", "docs/run-telemetry.jsonl",
                "docs/PROVENANCE.md", "LICENSE",
                "environment/Dockerfile", "environment/requirements.txt",
                ".github/workflows/ci.yml",
                "starter/app/__init__.py", "starter/app/dispatch_observability.py"):
        assert (TASK_ROOT / rel).exists(), rel
    for script in ("scripts/run.sh", "scripts/validate_structure.py", "scripts/mutation_check.py",
                   "scripts/audit_check.py", "scripts/run_telemetry.py", "solution/solve.sh"):
        assert (os.stat(TASK_ROOT / script).st_mode & 0o777) == 0o755, script
    assert len((TASK_ROOT / "instruction.md").read_text(encoding="utf-8")) >= 1200


def test_milestones_dag() -> None:
    ms = json.loads((TASK_ROOT / "milestones.json").read_text(encoding="utf-8"))
    nodes = {n["id"]: n for n in ms["milestones"]}
    assert len(nodes) >= 5 and {"M1", "M6"} <= set(nodes)
    for node in nodes.values():
        assert node["checkpoint"] and node["check"]
        assert all(dep in nodes for dep in node["depends_on"])
    indeg = {k: len(v["depends_on"]) for k, v in nodes.items()}
    children: dict[str, list[str]] = {k: [] for k in nodes}
    for k, v in nodes.items():
        for dep in v["depends_on"]:
            children[dep].append(k)
    stack = [k for k, d in indeg.items() if d == 0]
    visited = 0
    while stack:
        cur = stack.pop()
        visited += 1
        for nxt in children[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                stack.append(nxt)
    assert visited == len(nodes)
    assert sum(len(v["depends_on"]) for v in nodes.values()) >= 6
    assert "mermaid" in (TASK_ROOT / "docs" / "milestones.md").read_text(encoding="utf-8").lower()
    fields = set(ms["telemetry"]["fields"])
    assert set(TELEMETRY_FIELDS) <= fields


def test_run_telemetry() -> None:
    lines = (TASK_ROOT / "docs" / "run-telemetry.jsonl").read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines if line.strip()]
    ms = json.loads((TASK_ROOT / "milestones.json").read_text(encoding="utf-8"))
    expected = {n["id"] for n in ms["milestones"]}
    assert {str(r["milestone_id"]) for r in rows} == expected
    for row in rows:
        for field in TELEMETRY_FIELDS:
            assert field in row, field
        assert isinstance(row["wait_ms"], (int, float)) and row["wait_ms"] >= 0
        assert isinstance(row["tokens_in"], int) and isinstance(row["tokens_out"], int)
        assert isinstance(row["agent_turns"], int)
        assert row["timestamp"] and row["started_at"] and row["finished_at"]


def test_mutation_report() -> None:
    report = json.loads((TASK_ROOT / "docs" / "mutation_report.json").read_text(encoding="utf-8"))
    assert report["mutants"] >= 5
    assert report["killed"] == report["mutants"] and report["kill_rate"] == 1.0
    assert all(r["status"] == "killed" for r in report["results"])
    assert len(report["results"]) == report["mutants"]


def test_audit_record() -> None:
    audit = json.loads((TASK_ROOT / "docs" / "audit_record.json").read_text(encoding="utf-8"))
    assert audit["task_id"] == "17277"
    trial = audit["model_trial"]
    assert trial["status"] == "completed"
    assert trial["model"] and trial["model"] != "to-be-recorded-before-delivery"
    assert isinstance(trial["tokens_in"], int) and trial["tokens_in"] > 0
    assert isinstance(trial["tokens_out"], int) and trial["tokens_out"] > 0
    assert trial["run_at"] and trial["result"] in {"passed", "failed", "partial"}
    checks = audit["anti_cheat"]["checks"]
    assert len(checks) >= 4
    assert audit["anti_cheat"]["status"] == "passed"
    assert all(c["passed"] is True for c in checks)
    assert audit["anti_cheat"]["audited_at"]


def test_sources_license() -> None:
    text = (TASK_ROOT / "docs" / "SOURCES.md").read_text(encoding="utf-8")
    for kw in ("原创", "AI 训练", "授权", "许可", "不含任何真实生产数据"):
        assert kw in text, kw
    license_text = (TASK_ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in license_text
    provenance = (TASK_ROOT / "docs" / "PROVENANCE.md").read_text(encoding="utf-8")
    assert "17277" in provenance


def test_environment_reproducible() -> None:
    reqs = (TASK_ROOT / "environment" / "requirements.txt").read_text(encoding="utf-8")
    for pkg in ("pytest==", "PyYAML==", "ruff==", "mypy=="):
        assert pkg in reqs, pkg
    dockerfile = (TASK_ROOT / "environment" / "Dockerfile").read_text(encoding="utf-8")
    assert "FROM python:3.12" in dockerfile
    ci = (TASK_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "scripts/run.sh" in ci and "scripts/audit_check.py" in ci


def test_docs_have_no_absolute_paths() -> None:
    for rel in ("docs/test-results.txt", "docs/reproduce.md", "README.md"):
        text = (TASK_ROOT / rel).read_text(encoding="utf-8")
        for prefix in ("workspace", "home", "Users"):
            assert ("/" + prefix + "/") not in text, rel


# -- helpers -----------------------------------------------------------------
def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    ob.init_db(conn)
    return conn


def _ev(event_id: str, order_id: str, stage: str, at: float) -> dict[str, Any]:
    return {"event_id": event_id, "order_id": order_id, "stage": stage, "at": at}


def test_init_db_creates_expected_schema_idempotently() -> None:
    conn = sqlite3.connect(":memory:")
    ob.init_db(conn)
    ob.init_db(conn)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    assert {"events", "alerts"} <= tables
    event_cols = {r[1] for r in conn.execute("PRAGMA table_info(events)").fetchall()}
    assert {"event_id", "order_id", "stage", "at", "arrived_at"} <= event_cols
    alert_cols = {r[1] for r in conn.execute("PRAGMA table_info(alerts)").fetchall()}
    assert {"name", "fingerprint", "state", "at"} <= alert_cols
    pk = [r[1] for r in conn.execute("PRAGMA table_info(events)").fetchall() if r[5]]
    assert pk == ["event_id"]


# -- ingestion / timeline ----------------------------------------------------
def test_ingest_validation_and_duplicates() -> None:
    conn = _db()
    events = [
        _ev("e1", "o1", "CREATED", 0.0),
        _ev("e2", "o1", "MATCHED", 100.0),
        _ev("e3", "o1", "ACCEPTED", 160.0),
    ]
    assert ob.ingest_events(conn, events, 1.0) == 3
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 3
    with pytest.raises(ob.DuplicateEvent):
        ob.ingest_events(conn, [_ev("e1", "o2", "CREATED", 5.0)], 2.0)
    with pytest.raises(ob.InvalidStage):
        ob.ingest_events(conn, [_ev("e9", "o2", "FLYING", 5.0)], 2.0)
    with pytest.raises(ob.InvalidTimestamp):
        ob.ingest_events(conn, [_ev("e9", "o2", "CREATED", -1.0)], 2.0)
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 3


def test_ingest_batch_atomicity_and_within_batch_duplicate() -> None:
    conn = _db()
    good = _ev("g1", "o1", "CREATED", 0.0)
    with pytest.raises(ob.InvalidStage):
        ob.ingest_events(conn, [good, _ev("bad", "o1", "NOPE", 1.0)], 1.0)
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
    with pytest.raises(ob.InvalidTimestamp):
        ob.ingest_events(conn, [good, _ev("bad2", "o1", "MATCHED", -0.5)], 1.0)
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
    with pytest.raises(ob.DuplicateEvent):
        ob.ingest_events(conn, [_ev("d1", "o1", "CREATED", 0.0), _ev("d1", "o2", "MATCHED", 1.0)], 1.0)
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
    with pytest.raises(ValueError):
        ob.ingest_events(conn, [_ev("", "o1", "CREATED", 0.0)], 1.0)
    with pytest.raises(ValueError):
        ob.ingest_events(conn, [_ev("v1", "", "CREATED", 0.0)], 1.0)
    assert ob.ingest_events(conn, [good], 1.0) == 1
    assert conn.execute("SELECT arrived_at FROM events WHERE event_id='g1'").fetchone()[0] == 1.0


def test_timeline_rebuild_and_out_of_order() -> None:
    conn = _db()
    ob.ingest_events(conn, [
        _ev("a1", "o1", "CREATED", 0.0),
        _ev("a2", "o1", "MATCHED", 100.0),
        _ev("a3", "o1", "ACCEPTED", 160.0),
        _ev("a4", "o1", "PICKED_UP", 600.0),
        _ev("a5", "o1", "DELIVERED", 1500.0),
    ], 1.0)
    tl = ob.build_timeline(conn, "o1")
    assert tl["stages"] == ["CREATED", "MATCHED", "ACCEPTED", "PICKED_UP", "DELIVERED"]
    assert tl["out_of_order"] is False
    assert tl["durations"] == [
        {"from": "CREATED", "to": "MATCHED", "sec": 100.0},
        {"from": "MATCHED", "to": "ACCEPTED", "sec": 60.0},
        {"from": "ACCEPTED", "to": "PICKED_UP", "sec": 440.0},
        {"from": "PICKED_UP", "to": "DELIVERED", "sec": 900.0},
    ]
    assert tl["total_sec"] == 1500.0 and tl["terminal"] is True
    ob.ingest_events(conn, [_ev("b1", "o2", "MATCHED", 100.0), _ev("b2", "o2", "CREATED", 0.0)], 2.0)
    tl2 = ob.build_timeline(conn, "o2")
    assert tl2["out_of_order"] is True
    assert tl2["stages"] == ["CREATED", "MATCHED"]
    assert tl2["total_sec"] == 100.0 and tl2["terminal"] is False
    ob.ingest_events(conn, [
        _ev("c1", "o3", "ACCEPTED", 50.0),
        _ev("c2", "o3", "CREATED", 50.0),
        _ev("c3", "o3", "MATCHED", 50.0),
    ], 3.0)
    tl3 = ob.build_timeline(conn, "o3")
    assert tl3["stages"] == ["CREATED", "MATCHED", "ACCEPTED"]
    assert all(d["sec"] == 0.0 for d in tl3["durations"])
    with pytest.raises(ob.UnknownOrder):
        ob.build_timeline(conn, "missing")


def test_timeline_tie_break_and_cancelled_rank() -> None:
    conn = _db()
    ob.ingest_events(conn, [
        _ev("t3", "o1", "MATCHED", 10.0),
        _ev("t1", "o1", "MATCHED", 10.0),
        _ev("t2", "o1", "MATCHED", 10.0),
        _ev("t4", "o1", "CANCELLED", 10.0),
        _ev("t5", "o1", "DELIVERED", 10.0),
    ], 1.0)
    tl = ob.build_timeline(conn, "o1")
    assert tl["stages"] == ["MATCHED", "MATCHED", "MATCHED", "DELIVERED", "CANCELLED"]
    assert tl["total_sec"] == 0.0 and tl["terminal"] is True
    assert tl["out_of_order"] is False
    ob.ingest_events(conn, [_ev("u1", "o2", "CANCELLED", 20.0), _ev("u2", "o2", "CREATED", 5.0)], 2.0)
    tl2 = ob.build_timeline(conn, "o2")
    assert tl2["stages"] == ["CREATED", "CANCELLED"] and tl2["terminal"] is True
    assert tl2["durations"] == [{"from": "CREATED", "to": "CANCELLED", "sec": 15.0}]
    assert tl2["out_of_order"] is True


# -- percentiles / histogram --------------------------------------------------
def test_stage_percentiles_linear_interpolation() -> None:
    conn = _db()
    for i, duration in enumerate([10.0, 20.0, 30.0, 40.0, 50.0]):
        oid = f"o{i}"
        ob.ingest_events(conn, [
            _ev(f"{oid}-c", oid, "CREATED", 0.0),
            _ev(f"{oid}-d", oid, "DELIVERED", duration),
        ], 1.0)
    result = ob.stage_percentiles(conn, "CREATED", "DELIVERED", (0, 50, 90, 95, 99, 100))
    assert result[0.0] == 10.0
    assert result[50.0] == 30.0
    assert result[90.0] == 46.0
    assert result[95.0] == 48.0
    assert result[99.0] == 49.6
    assert result[100.0] == 50.0
    with pytest.raises(ob.NoSamples):
        ob.stage_percentiles(conn, "MATCHED", "DELIVERED")
    with pytest.raises(ob.InvalidStage):
        ob.stage_percentiles(conn, "BOGUS", "DELIVERED")
    with pytest.raises(ValueError):
        ob.stage_percentiles(conn, "CREATED", "DELIVERED", (101,))


def test_percentiles_skip_orders_without_ordered_pair() -> None:
    conn = _db()
    # o1: CREATED at 0, DELIVERED at 30, then a second DELIVERED at 99 -> first one after CREATED wins.
    ob.ingest_events(conn, [
        _ev("p1", "o1", "CREATED", 0.0), _ev("p2", "o1", "DELIVERED", 30.0),
        _ev("p3", "o1", "DELIVERED", 99.0),
    ], 1.0)
    # o2: DELIVERED before CREATED in time -> no ordered pair (to is before from in timeline order).
    ob.ingest_events(conn, [
        _ev("q1", "o2", "DELIVERED", 5.0), _ev("q2", "o2", "CREATED", 50.0),
    ], 1.0)
    # o3: only one stage.
    ob.ingest_events(conn, [_ev("r1", "o3", "CREATED", 0.0)], 1.0)
    # o4: valid pair 0 -> 60.
    ob.ingest_events(conn, [_ev("s1", "o4", "CREATED", 0.0), _ev("s2", "o4", "DELIVERED", 60.0)], 1.0)
    result = ob.stage_percentiles(conn, "CREATED", "DELIVERED", (50, 100))
    assert result == {50.0: 45.0, 100.0: 60.0}
    # single-sample case
    conn2 = _db()
    ob.ingest_events(conn2, [_ev("x1", "o1", "CREATED", 0.0), _ev("x2", "o1", "DELIVERED", 12.34567)], 1.0)
    assert ob.stage_percentiles(conn2, "CREATED", "DELIVERED", (50, 99)) == {50.0: 12.346, 99.0: 12.346}
    with pytest.raises(ValueError):
        ob.stage_percentiles(conn2, "CREATED", "DELIVERED", (-1,))


def test_histogram_boundaries() -> None:
    samples = [5.0, 10.0, 10.01, 20.0, 30.0, 30.01]
    counts = ob.histogram(samples, [10.0, 20.0, 30.0])
    assert counts == {"<=10": 2, "(10,20]": 2, "(20,30]": 1, ">30": 1}
    assert ob.histogram([], [10.0, 20.0]) == {"<=10": 0, "(10,20]": 0, ">20": 0}
    fractional = ob.histogram([10.5, 10.6, 25.0], [10.5, 20.5])
    assert fractional == {"<=10.5": 1, "(10.5,20.5]": 1, ">20.5": 1}
    with pytest.raises(ValueError):
        ob.histogram([1.0], [])
    with pytest.raises(ValueError):
        ob.histogram([1.0], [20.0, 10.0])
    with pytest.raises(ValueError):
        ob.histogram([1.0], [10.0, 10.0])


def test_histogram_extremes_and_single_bound() -> None:
    assert ob.histogram([-5.0, 0.0, 11.0], [0.0]) == {"<=0": 2, ">0": 1}
    assert ob.histogram([0.0], [-1.5, 0.0, 2.25]) == {"<=-1.5": 0, "(-1.5,0]": 1, "(0,2.25]": 0, ">2.25": 0}
    assert ob.histogram([100.0], [10.0]) == {"<=10": 0, ">10": 1}


# -- stalled / snapshot -------------------------------------------------------
def test_detect_stalled_boundary_and_sorting() -> None:
    conn = _db()
    ob.ingest_events(conn, [
        _ev("s1", "o1", "CREATED", 900.0), _ev("s2", "o1", "ACCEPTED", 1000.0),
        _ev("s3", "o2", "MATCHED", 500.0),
        _ev("s4", "o3", "CREATED", 0.0), _ev("s5", "o3", "DELIVERED", 100.0),
        _ev("s6", "o4", "CREATED", 0.0), _ev("s7", "o4", "CANCELLED", 900.0),
    ], 1.0)
    stalled = ob.detect_stalled(conn, 2800.0, 1800.0)
    assert stalled == [
        {"order_id": "o2", "stage": "MATCHED", "age_sec": 2300.0},
        {"order_id": "o1", "stage": "ACCEPTED", "age_sec": 1800.0},
    ]
    assert ob.detect_stalled(conn, 2799.99, 1800.0) == [
        {"order_id": "o2", "stage": "MATCHED", "age_sec": 2299.99},
    ]
    assert ob.detect_stalled(conn, 2800.0, 5000.0) == []
    with pytest.raises(ValueError):
        ob.detect_stalled(conn, 2800.0, 0.0)


def test_pipeline_snapshot() -> None:
    conn = _db()
    ob.ingest_events(conn, [
        _ev("p1", "o1", "CREATED", 0.0), _ev("p2", "o1", "ACCEPTED", 1000.0),
        _ev("p3", "o2", "MATCHED", 2900.0),
        _ev("p4", "o3", "CREATED", 0.0), _ev("p5", "o3", "DELIVERED", 100.0),
        _ev("p6", "o4", "CREATED", 0.0), _ev("p7", "o4", "CANCELLED", 50.0),
    ], 1.0)
    snap = ob.pipeline_snapshot(conn, 3000.0)
    assert snap["stages"] == {
        "ACCEPTED": {"open": 1, "oldest_age_sec": 2000.0},
        "MATCHED": {"open": 1, "oldest_age_sec": 100.0},
    }
    assert snap["total_open"] == 2
    assert snap["stalled_orders"] == 1


def test_pipeline_snapshot_empty_and_rounding() -> None:
    conn = _db()
    assert ob.pipeline_snapshot(conn, 100.0) == {"stages": {}, "total_open": 0, "stalled_orders": 0}
    ob.ingest_events(conn, [
        _ev("r1", "o1", "PICKED_UP", 10.0),
        _ev("r2", "o2", "PICKED_UP", 20.0),
        _ev("r3", "o3", "PICKED_UP", 30.0),
    ], 1.0)
    snap = ob.pipeline_snapshot(conn, 3010.1234)
    assert snap["stages"]["PICKED_UP"]["open"] == 3
    assert snap["stages"]["PICKED_UP"]["oldest_age_sec"] == round(3000.1234, 3)
    assert snap["total_open"] == 3 and snap["stalled_orders"] == 3


# -- alert state machine / dedupe ---------------------------------------------
def test_alert_state_machine_pending_firing_resolve() -> None:
    sm = ob.AlertStateMachine(for_sec=60.0, cooldown_sec=300.0)
    assert sm.observe("latency", 100.0, 50.0, 0.0) == "PENDING"
    assert sm.observe("latency", 100.0, 50.0, 59.9) == "NOOP"
    assert sm.observe("latency", 100.0, 50.0, 60.0) == "FIRING"
    assert sm.observe("latency", 100.0, 50.0, 100.0) == "NOOP"
    assert sm.observe("latency", 100.0, 50.0, 360.0) == "FIRING"
    assert sm.observe("latency", 100.0, 50.0, 400.0) == "NOOP"
    assert sm.observe("latency", 10.0, 50.0, 500.0) == "RESOLVED"
    assert sm.observe("latency", 10.0, 50.0, 510.0) == "NOOP"
    assert sm.observe("latency", 50.0, 50.0, 520.0) == "PENDING"
    assert sm.observe("latency", 50.0, 50.0, 580.0) == "FIRING"
    assert [e["state"] for e in sm.history] == ["PENDING", "FIRING", "FIRING", "RESOLVED", "PENDING", "FIRING"]
    snap = sm.snapshot()
    assert snap["latency:{}"]["state"] == "FIRING"
    assert snap["latency:{}"]["pending_since"] == 520.0
    assert snap["latency:{}"]["last_fired"] == 580.0
    assert sm.observe("latency", 100.0, 50.0, 0.0, {"zone": "A"}) == "PENDING"
    assert "latency:{\"zone\":\"A\"}" in sm.snapshot()
    immediate = ob.AlertStateMachine(for_sec=0.0, cooldown_sec=10.0)
    assert immediate.observe("err", 5.0, 5.0, 0.0) == "PENDING"
    assert immediate.observe("err", 5.0, 5.0, 0.0) == "FIRING"
    with pytest.raises(ValueError):
        ob.AlertStateMachine(for_sec=-1.0)


def test_alert_state_machine_labels_pending_resolve_and_cooldown() -> None:
    sm = ob.AlertStateMachine(for_sec=30.0, cooldown_sec=120.0)
    labels_a = {"zone": "A", "tier": "gold"}
    labels_b = {"zone": "B", "tier": "gold"}
    assert sm.observe("stall", 10.0, 10.0, 0.0, labels_a) == "PENDING"
    assert sm.observe("stall", 10.0, 10.0, 0.0, labels_b) == "PENDING"
    assert "stall:{\"tier\":\"gold\",\"zone\":\"A\"}" in sm.snapshot()
    # recovery from PENDING does not fire and resets pending_since
    assert sm.observe("stall", 9.99, 10.0, 10.0, labels_a) == "RESOLVED"
    assert sm.snapshot()["stall:{\"tier\":\"gold\",\"zone\":\"A\"}"]["pending_since"] is None
    assert sm.observe("stall", 9.0, 10.0, 11.0, labels_a) == "NOOP"
    # re-breach after RESOLVED starts a fresh PENDING window
    assert sm.observe("stall", 10.0, 10.0, 12.0, labels_a) == "PENDING"
    assert sm.observe("stall", 10.0, 10.0, 41.9, labels_a) == "NOOP"
    assert sm.observe("stall", 10.0, 10.0, 42.0, labels_a) == "FIRING"
    # cooldown exact boundary fires again, just before does not
    assert sm.observe("stall", 10.0, 10.0, 161.9, labels_a) == "NOOP"
    assert sm.observe("stall", 10.0, 10.0, 162.0, labels_a) == "FIRING"
    # label B still in PENDING and fires at its own boundary
    assert sm.observe("stall", 10.0, 10.0, 29.9, labels_b) == "NOOP"
    assert sm.observe("stall", 10.0, 10.0, 30.0, labels_b) == "FIRING"
    states = [e["state"] for e in sm.history]
    assert states == ["PENDING", "PENDING", "RESOLVED", "PENDING", "FIRING", "FIRING", "FIRING"]
    assert all(set(e) == {"at", "fingerprint", "state"} for e in sm.history)
    with pytest.raises(ValueError):
        ob.AlertStateMachine(cooldown_sec=-0.1)
    assert list(sm.snapshot()) == sorted(sm.snapshot())


def test_dedupe_alerts_windows() -> None:
    alerts = [
        {"at": 0.0, "fingerprint": "A", "severity": "high"},
        {"at": 0.0, "fingerprint": "B", "severity": "low"},
        {"at": 100.0, "fingerprint": "A", "severity": "high"},
        {"at": 300.0, "fingerprint": "A", "severity": "high"},
        {"at": 301.0, "fingerprint": "A", "severity": "high"},
        {"at": 10.0, "fingerprint": "B", "severity": "low"},
    ]
    kept = ob.dedupe_alerts(alerts, window_sec=300.0)
    assert [(k["at"], k["fingerprint"]) for k in kept] == [
        (0.0, "A"), (0.0, "B"), (300.0, "A"),
    ]
    unordered = [
        {"at": 301.0, "fingerprint": "A"},
        {"at": 1.0, "fingerprint": "A"},
        {"at": 300.0, "fingerprint": "A"},
    ]
    assert [k["at"] for k in ob.dedupe_alerts(unordered, 300.0)] == [1.0, 301.0]
    assert ob.dedupe_alerts(alerts, 1.0) == sorted(alerts, key=lambda a: (a["at"], a["fingerprint"]))
    with pytest.raises(ValueError):
        ob.dedupe_alerts(alerts, 0.0)


def test_dedupe_alerts_boundary_and_input_immutability() -> None:
    alerts = [
        {"at": 10.0, "fingerprint": "A", "severity": "high"},
        {"at": 10.0, "fingerprint": "A", "severity": "high"},
        {"at": 19.99, "fingerprint": "A", "severity": "high"},
        {"at": 20.0, "fingerprint": "A", "severity": "high"},
        {"at": 39.99, "fingerprint": "A", "severity": "high"},
        {"at": 40.0, "fingerprint": "A", "severity": "high"},
    ]
    before = json.dumps(alerts, sort_keys=True)
    kept = ob.dedupe_alerts(alerts, window_sec=10.0)
    # kept: 10.0 (first), 20.0 (10s later, boundary kept), 39.99 (19.99s later); 40.0 is 0.01s after 39.99 -> suppressed
    assert [k["at"] for k in kept] == [10.0, 20.0, 39.99]
    assert json.dumps(alerts, sort_keys=True) == before
    assert ob.dedupe_alerts([], 10.0) == []


def test_randomized_consistency_with_oracle() -> None:
    rng = random.Random(17277)
    stages = ["CREATED", "MATCHED", "ACCEPTED", "PICKED_UP", "DELIVERED", "CANCELLED"]
    rank = {s: i for i, s in enumerate(stages)}
    conn = _db()
    oracle: dict[str, list[tuple[float, int, str]]] = {}
    ingest_max: dict[str, float] = {}
    ooo: dict[str, bool] = {}
    event_rows: list[dict[str, Any]] = []
    for order_idx in range(15):
        oid = f"ord{order_idx:02d}"
        chosen = rng.sample(stages, rng.randint(1, len(stages)))
        for ev_idx, stage in enumerate(chosen):
            at = float(rng.randint(0, 12)) * 7.5
            eid = f"{oid}-{ev_idx:02d}"
            event_rows.append(_ev(eid, oid, stage, at))
    rng.shuffle(event_rows)
    for ev in event_rows:
        oid = ev["order_id"]
        prev_max = ingest_max.get(oid, float("-inf"))
        if ev["at"] < prev_max:
            ooo[oid] = True
        ingest_max[oid] = max(prev_max, ev["at"])
        oracle.setdefault(oid, []).append((ev["at"], rank[ev["stage"]], ev["event_id"]))
    assert ob.ingest_events(conn, event_rows, 99.0) == len(event_rows)
    now = 1000.0
    expected_stalled: list[dict[str, Any]] = []
    expected_snapshot_stages: dict[str, list[float]] = {}
    for oid, rows in oracle.items():
        rows.sort()
        tl = ob.build_timeline(conn, oid)
        assert tl["stages"] == [stages[r[1]] for r in rows]
        assert tl["out_of_order"] is ooo.get(oid, False)
        assert tl["total_sec"] == round(rows[-1][0] - rows[0][0], 3)
        assert tl["durations"] == [
            {"from": stages[prev[1]], "to": stages[cur[1]], "sec": round(cur[0] - prev[0], 3)}
            for prev, cur in zip(rows, rows[1:], strict=False)
        ]
        last_stage = stages[rows[-1][1]]
        last_at = rows[-1][0]
        if last_stage in ("DELIVERED", "CANCELLED"):
            assert tl["terminal"] is True
            continue
        assert tl["terminal"] is False
        age = now - last_at
        expected_snapshot_stages.setdefault(last_stage, []).append(age)
        if age >= 1800.0:
            expected_stalled.append({"order_id": oid, "stage": last_stage, "age_sec": round(age, 3)})
    expected_stalled.sort(key=lambda row: (-row["age_sec"], row["order_id"]))
    assert ob.detect_stalled(conn, now) == expected_stalled
    snap = ob.pipeline_snapshot(conn, now)
    assert snap["total_open"] == sum(len(v) for v in expected_snapshot_stages.values())
    assert snap["stalled_orders"] == len(expected_stalled)
    assert snap["stages"] == {
        stage: {"open": len(ages), "oldest_age_sec": round(max(ages), 3)}
        for stage, ages in sorted(expected_snapshot_stages.items())
    }
