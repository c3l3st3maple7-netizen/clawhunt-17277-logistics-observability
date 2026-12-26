"""Reference solution for Harbor task #17277.

物流派单事件流可观测性：乱序时间线重建、阶段耗时直方图分位、停滞运单检测与多窗口告警状态机。
"""
from __future__ import annotations

import bisect
import json
import math
import sqlite3
from typing import Any

STAGES = ("CREATED", "MATCHED", "ACCEPTED", "PICKED_UP", "DELIVERED", "CANCELLED")
STAGE_RANK = {stage: idx for idx, stage in enumerate(STAGES)}
TERMINAL_STAGES = ("DELIVERED", "CANCELLED")
DEFAULT_STALL_THRESHOLD_SEC = 1800.0


class ObservabilityError(Exception):
    """Base error for the dispatch observability module."""


class InvalidStage(ObservabilityError):
    """Raised when an event stage is unknown."""


class InvalidTimestamp(ObservabilityError):
    """Raised when an event timestamp is negative."""


class DuplicateEvent(ObservabilityError):
    """Raised when an event id is ingested twice."""


class UnknownOrder(ObservabilityError):
    """Raised when an order has no events."""


class NoSamples(ObservabilityError):
    """Raised when a statistic has no samples."""


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS events(
            event_id TEXT PRIMARY KEY,
            order_id TEXT NOT NULL,
            stage TEXT NOT NULL,
            at REAL NOT NULL,
            arrived_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS alerts(
            alert_id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            state TEXT NOT NULL,
            at REAL NOT NULL
        );
        """
    )
    conn.commit()


def ingest_events(conn: sqlite3.Connection, events: list[dict[str, Any]], arrived_at: float = 0.0) -> int:
    seen: set[str] = set()
    for ev in events:
        event_id = ev.get("event_id")
        order_id = ev.get("order_id")
        if not isinstance(event_id, str) or not event_id:
            raise ValueError("event_id must be a non-empty string")
        if not isinstance(order_id, str) or not order_id:
            raise ValueError("order_id must be a non-empty string")
        stage = ev.get("stage")
        if stage not in STAGE_RANK:
            raise InvalidStage(stage)
        at = float(ev["at"])
        if at < 0:
            raise InvalidTimestamp(at)
        if event_id in seen or conn.execute("SELECT 1 FROM events WHERE event_id = ?", (event_id,)).fetchone() is not None:
            raise DuplicateEvent(event_id)
        seen.add(event_id)
    for ev in events:
        conn.execute(
            "INSERT INTO events(event_id, order_id, stage, at, arrived_at) VALUES(?, ?, ?, ?, ?)",
            (str(ev["event_id"]), str(ev["order_id"]), str(ev["stage"]), float(ev["at"]), float(arrived_at)),
        )
    conn.commit()
    return len(events)


def _order_ids(conn: sqlite3.Connection) -> list[str]:
    return [str(r[0]) for r in conn.execute("SELECT DISTINCT order_id FROM events ORDER BY order_id ASC").fetchall()]


def _ordered_events(conn: sqlite3.Connection, order_id: str) -> list[tuple[str, float]]:
    rows = conn.execute("SELECT event_id, stage, at FROM events WHERE order_id = ?", (order_id,)).fetchall()
    ordered = sorted(rows, key=lambda r: (float(r[2]), STAGE_RANK[str(r[1])], str(r[0])))
    return [(str(r[1]), float(r[2])) for r in ordered]


def build_timeline(conn: sqlite3.Connection, order_id: str) -> dict[str, Any]:
    ordered = _ordered_events(conn, order_id)
    if not ordered:
        raise UnknownOrder(order_id)
    ingest_rows = conn.execute("SELECT at FROM events WHERE order_id = ? ORDER BY rowid ASC", (order_id,)).fetchall()
    max_seen = -math.inf
    out_of_order = False
    for (at_val,) in ingest_rows:
        current = float(at_val)
        if current < max_seen:
            out_of_order = True
        if current > max_seen:
            max_seen = current
    stages = [stage for stage, _at in ordered]
    durations: list[dict[str, Any]] = []
    for prev, cur in zip(ordered, ordered[1:], strict=False):
        durations.append({"from": prev[0], "to": cur[0], "sec": round(cur[1] - prev[1], 3)})
    total_sec = round(ordered[-1][1] - ordered[0][1], 3)
    return {
        "order_id": order_id,
        "stages": stages,
        "out_of_order": out_of_order,
        "durations": durations,
        "total_sec": total_sec,
        "terminal": stages[-1] in TERMINAL_STAGES,
    }


def _percentile(sorted_samples: list[float], p: float) -> float:
    n = len(sorted_samples)
    if n == 1:
        return round(sorted_samples[0], 3)
    rank = (n - 1) * p / 100.0
    lo = int(math.floor(rank))
    hi = int(math.ceil(rank))
    value = sorted_samples[lo] + (sorted_samples[hi] - sorted_samples[lo]) * (rank - lo)
    return round(value, 3)


def stage_percentiles(
    conn: sqlite3.Connection,
    from_stage: str,
    to_stage: str,
    percentiles: tuple[float, ...] = (50, 90, 95, 99),
) -> dict[float, float]:
    if from_stage not in STAGE_RANK:
        raise InvalidStage(from_stage)
    if to_stage not in STAGE_RANK:
        raise InvalidStage(to_stage)
    for p in percentiles:
        if not (0.0 <= p <= 100.0):
            raise ValueError("percentile must be in [0, 100]")
    samples: list[float] = []
    for order_id in _order_ids(conn):
        ordered = _ordered_events(conn, order_id)
        start_idx = next((i for i, (s, _at) in enumerate(ordered) if s == from_stage), None)
        if start_idx is None:
            continue
        end_idx = next((j for j in range(start_idx + 1, len(ordered)) if ordered[j][0] == to_stage), None)
        if end_idx is None:
            continue
        samples.append(ordered[end_idx][1] - ordered[start_idx][1])
    if not samples:
        raise NoSamples((from_stage, to_stage))
    samples.sort()
    return {float(p): _percentile(samples, float(p)) for p in percentiles}


def _fmt_bound(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


def histogram(samples: list[float], bounds: list[float]) -> dict[str, int]:
    if not bounds:
        raise ValueError("bounds must be non-empty")
    numeric = [float(b) for b in bounds]
    for i in range(len(numeric) - 1):
        if numeric[i] >= numeric[i + 1]:
            raise ValueError("bounds must be strictly ascending")
    keys = [f"<={_fmt_bound(numeric[0])}"]
    for i in range(len(numeric) - 1):
        keys.append(f"({_fmt_bound(numeric[i])},{_fmt_bound(numeric[i + 1])}]")
    keys.append(f">{_fmt_bound(numeric[-1])}")
    counts: dict[str, int] = dict.fromkeys(keys, 0)
    for value in samples:
        idx = bisect.bisect_left(numeric, float(value))
        counts[keys[idx]] += 1
    return counts


def detect_stalled(conn: sqlite3.Connection, now: float, threshold_sec: float = DEFAULT_STALL_THRESHOLD_SEC) -> list[dict[str, Any]]:
    if threshold_sec <= 0:
        raise ValueError("threshold_sec must be positive")
    stalled: list[dict[str, Any]] = []
    for order_id in _order_ids(conn):
        ordered = _ordered_events(conn, order_id)
        last_stage, last_at = ordered[-1]
        if last_stage in TERMINAL_STAGES:
            continue
        age = now - last_at
        if age >= threshold_sec:
            stalled.append({"order_id": order_id, "stage": last_stage, "age_sec": round(age, 3)})
    stalled.sort(key=lambda row: (-float(row["age_sec"]), str(row["order_id"])))
    return stalled


def pipeline_snapshot(conn: sqlite3.Connection, now: float) -> dict[str, Any]:
    open_by_stage: dict[str, list[float]] = {}
    for order_id in _order_ids(conn):
        ordered = _ordered_events(conn, order_id)
        last_stage, last_at = ordered[-1]
        if last_stage in TERMINAL_STAGES:
            continue
        open_by_stage.setdefault(last_stage, []).append(now - last_at)
    stages: dict[str, Any] = {}
    total_open = 0
    stalled = 0
    for stage in sorted(open_by_stage):
        ages = open_by_stage[stage]
        stages[stage] = {"open": len(ages), "oldest_age_sec": round(max(ages), 3)}
        total_open += len(ages)
        stalled += sum(1 for age in ages if age >= DEFAULT_STALL_THRESHOLD_SEC)
    return {"stages": stages, "total_open": total_open, "stalled_orders": stalled}


class AlertStateMachine:
    def __init__(self, for_sec: float = 60.0, cooldown_sec: float = 300.0) -> None:
        if for_sec < 0 or cooldown_sec < 0:
            raise ValueError("for_sec and cooldown_sec must be non-negative")
        self.for_sec = float(for_sec)
        self.cooldown_sec = float(cooldown_sec)
        self._state: dict[str, dict[str, Any]] = {}
        self.history: list[dict[str, Any]] = []

    @staticmethod
    def _fingerprint(name: str, labels: dict[str, str] | None) -> str:
        norm = json.dumps(labels or {}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return f"{name}:{norm}"

    def _emit(self, now: float, fingerprint: str, state: str) -> None:
        self.history.append({"at": float(now), "fingerprint": fingerprint, "state": state})

    def observe(
        self,
        name: str,
        value: float,
        threshold: float,
        now: float,
        labels: dict[str, str] | None = None,
    ) -> str:
        fingerprint = self._fingerprint(name, labels)
        st = self._state.setdefault(fingerprint, {"state": "OK", "pending_since": None, "last_fired": None})
        breach = value >= threshold
        if breach:
            if st["state"] in ("OK", "RESOLVED"):
                st["state"] = "PENDING"
                st["pending_since"] = float(now)
                self._emit(now, fingerprint, "PENDING")
                return "PENDING"
            if st["state"] == "PENDING":
                if now - float(st["pending_since"]) >= self.for_sec:
                    st["state"] = "FIRING"
                    st["last_fired"] = float(now)
                    self._emit(now, fingerprint, "FIRING")
                    return "FIRING"
                return "NOOP"
            if st["state"] == "FIRING":
                if now - float(st["last_fired"]) >= self.cooldown_sec:
                    st["last_fired"] = float(now)
                    self._emit(now, fingerprint, "FIRING")
                    return "FIRING"
                return "NOOP"
        if st["state"] in ("PENDING", "FIRING"):
            st["state"] = "RESOLVED"
            st["pending_since"] = None
            self._emit(now, fingerprint, "RESOLVED")
            return "RESOLVED"
        st["state"] = "OK"
        return "NOOP"

    def snapshot(self) -> dict[str, Any]:
        return {
            fp: {
                "state": st["state"],
                "pending_since": st["pending_since"],
                "last_fired": st["last_fired"],
            }
            for fp, st in sorted(self._state.items())
        }


def dedupe_alerts(alerts: list[dict[str, Any]], window_sec: float = 300.0) -> list[dict[str, Any]]:
    if window_sec <= 0:
        raise ValueError("window_sec must be positive")
    ordered = sorted(alerts, key=lambda a: (float(a["at"]), str(a["fingerprint"])))
    kept: list[dict[str, Any]] = []
    last_by: dict[str, float] = {}
    for alert in ordered:
        fingerprint = str(alert["fingerprint"])
        at = float(alert["at"])
        last = last_by.get(fingerprint)
        if last is not None and at - last < window_sec:
            continue
        kept.append(alert)
        last_by[fingerprint] = at
    return kept
