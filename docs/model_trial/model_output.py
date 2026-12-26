"""Dispatch observability module."""

import json
import math
import sqlite3
from collections import defaultdict
from datetime import datetime


STAGES = ("CREATED", "MATCHED", "ACCEPTED", "PICKED_UP", "DELIVERED", "CANCELLED")
STAGE_RANK = {s: i for i, s in enumerate(STAGES)}
TERMINAL_STAGES = ("DELIVERED", "CANCELLED")
DEFAULT_STALL_THRESHOLD_SEC = 1800.0


class ObservabilityError(Exception):
    pass


class InvalidStage(ObservabilityError):
    pass


class InvalidTimestamp(ObservabilityError):
    pass


class DuplicateEvent(ObservabilityError):
    pass


class UnknownOrder(ObservabilityError):
    pass


def init_db(conn: sqlite3.Connection) -> None:
    c = conn.cursor()
    c.execute(
        "CREATE TABLE IF NOT EXISTS events("
        "event_id TEXT PRIMARY KEY,"
        "order_id TEXT NOT NULL,"
        "stage TEXT NOT NULL,"
        "at REAL NOT NULL,"
        "arrived_at REAL NOT NULL)"
    )
    c.execute(
        "CREATE TABLE IF NOT EXISTS alerts("
        "alert_id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "name TEXT NOT NULL,"
        "fingerprint TEXT NOT NULL,"
        "state TEXT NOT NULL,"
        "at REAL NOT NULL)"
    )
    conn.commit()


def ingest_events(conn: sqlite3.Connection, events: list, arrived_at: float = 0.0) -> int:
    for e in events:
        if not isinstance(e.get("event_id"), str) or not e["event_id"]:
            raise ValueError("invalid event_id")
        if not isinstance(e.get("order_id"), str) or not e["order_id"]:
            raise ValueError("invalid order_id")
        stage = e.get("stage")
        if stage not in STAGES:
            raise InvalidStage(stage)
        at = e.get("at", 0.0)
        if at < 0:
            raise InvalidTimestamp(at)
        eid = e["event_id"]
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM events WHERE event_id=?", (eid,))
        if cur.fetchone():
            raise DuplicateEvent(eid)
    try:
        for e in events:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO events(event_id,order_id,stage,at,arrived_at) VALUES(?,?,?,?,?)",
                (e["event_id"], e["order_id"], e["stage"], e["at"], arrived_at),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return len(events)


def build_timeline(conn: sqlite3.Connection, order_id: str) -> dict:
    cur = conn.cursor()
    cur.execute(
        "SELECT stage, at FROM events WHERE order_id=? ORDER BY at ASC, STAGE_RANK ASC, event_id ASC",
        (order_id,),
    )
    rows = cur.fetchall()
    if not rows:
        raise UnknownOrder(order_id)
    sorted_stages = [r[0] for r in rows]
    at_vals = [r[1] for r in rows]
    out_of_order = False
    max_at = float("-inf")
    for a in at_vals:
        if a < max_at:
            out_of_order = True
            break
        if a > max_at:
            max_at = a
    stages = sorted_stages
    durations = []
    for i in range(1, len(at_vals)):
        durations.append({"from": stages[i - 1], "to": stages[i], "sec": round(at_vals[i] - at_vals[i - 1], 3)})
    total_sec = round(at_vals[-1] - at_vals[0], 3)
    terminal = stages[-1] in TERMINAL_STAGES
    return {"order_id": order_id, "stages": stages, "out_of_order": out_of_order, "durations": durations, "total_sec": total_sec, "terminal": terminal}


def stage_percentiles(conn: sqlite3.Connection, from_stage: str, to_stage: str, percentiles=(50, 90, 95, 99)) -> dict:
    if from_stage not in STAGES or to_stage not in STAGES:
        raise InvalidStage(from_stage if from_stage not in STAGES else to_stage)
    for p in percentiles:
        if p < 0 or p > 100:
            raise ValueError(p)
    cur = conn.cursor()
    cur.execute("SELECT order_id FROM events GROUP BY order_id HAVING COUNT(*) > 0")
    order_ids = [r[0] for r in cur.fetchall()]
    order_ids.sort()
    samples = []
    for oid in order_ids:
        tl = build_timeline(conn, oid)
        if tl["terminal"]:
            continue
        stage_idx = -1
        for i, s in enumerate(tl["stages"]):
            if s == from_stage:
                stage_idx = i
                break
        if stage_idx < 0:
            continue
        found = -1
        for j in range(stage_idx + 1, len(tl["stages"])):
            if tl["stages"][j] == to_stage:
                found = j
                break
        if found < 0:
            continue
        samples.append(round(tl["durations"][found - stage_idx]["sec"], 3) if found > stage_idx else tl["stages"][found])
    # rebuild durations properly
    samples = []
    for oid in order_ids:
        tl = build_timeline(conn, oid)
        if tl["terminal"]:
            continue
        stage_idx = -1
        for i, s in enumerate(tl["stages"]):
            if s == from_stage:
                stage_idx = i
                break
        if stage_idx < 0:
            continue
        found = -1
        for j in range(stage_idx + 1, len(tl["stages"])):
            if tl["stages"][j] == to_stage:
                found = j
                break
        if found < 0:
            continue
        diff = round(tl["at_vals"][found] - tl["at_vals"][stage_idx], 3) if hasattr(tl, "at_vals") else 0
        # recalc from stored
        pass
    # simplify: use stored at from events
    cur2 = conn.cursor()
    cur2.execute("SELECT order_id, at, stage FROM events WHERE order_id IN ({}) ORDER BY order_id, at, stage".format(",".join("?" * len(order_ids))), order_ids)
    # Actually just compute from timeline already fetched
    samples = []
    for oid in order_ids:
        tl = build_timeline(conn, oid)
def stage_percentiles(conn: sqlite3.Connection, from_stage: str, to_stage: str, percentiles=(50, 90, 95, 99)) -> dict:
    if from_stage not in STAGES or to_stage not in STAGES:
        raise InvalidStage(from_stage if from_stage not in STAGES else to_stage)
    for p in percentiles:
        if p < 0 or p > 100:
            raise ValueError(p)
    cur = conn.cursor()
    cur.execute("SELECT order_id FROM events GROUP BY order_id HAVING COUNT(*) > 0")
    order_ids = sorted(r[0] for r in cur.fetchall())
    samples = []
    for oid in order_ids:
        tl = build_timeline(conn, oid)
        if tl["terminal"]:
            continue
        stage_idx = -1
        for i, s in enumerate(tl["stages"]):
            if s == from_stage:
                stage_idx = i
                break
        if stage_idx < 0:
            continue
        found = -1
        for j in range(stage_idx + 1, len(tl["stages"])):
            if tl["stages"][j] == to_stage:
                found = j
                break
        if found < 0:
            continue
        samples.append(round(tl["durations"][found - stage_idx]["sec"], 3))
    if not samples:
        raise NoSamples
    samples.sort()
    n = len(samples)
    result = {}
    for p in percentiles:
        rank = (n - 1) * p / 100.0
        lo = int(rank // 1)
        hi = int(rank // 1 + (1 if rank % 1 > 0 else 0))
        if lo == hi:
            value = samples[lo]
        else:
            f = rank - lo
            value = samples[lo] + (samples[hi] - samples[lo]) * f
        result[round(p, 3)] = round(value, 3)
    return result

def histogram(samples: list, bounds: list) -> dict:
    if not bounds:
        raise ValueError("bounds empty")
    for i in range(len(bounds) - 1):
        if bounds[i] >= bounds[i + 1]:
            raise ValueError("bounds not strict increasing")
    result = {}
    int_cache = {}
    for i, b in enumerate(bounds):
        key_str = f"<={b}"
        if b == int(b):
            int_b = int(b)
            key_str = f"<={int_b}"
            if int_b not in int_cache:
                int_cache[int_b] = f"<={int_b}"
            key_str = int_cache[int_b]
        else:
            key_str = f"<={b}"
        result[key_str] = 0
    last_key = f"> {bounds[-1]}"
    if bounds[-1] == int(bounds[-1]):
        last_key = f"> {int(bounds[-1])}"
    result[last_key] = 0
    if not samples:
        return result
    for s in samples:
        placed = False
        for i, b in enumerate(bounds):
            if s <= b:
                key = f"<={b}"
                if key in result:
                    result[key] += 1
                else:
                    if b == int(b):
                        key = f"<={int(b)}"
                    else:
                        key = f"<={b}"
                    result[key] = result.get(key, 0) + 1
                placed = True
                break
        if not placed:
            key = f"> {bounds[-1]}"
            if bounds[-1] == int(bounds[-1]):
                key = f"> {int(bounds[-1])}"
            result[key] = result.get(key, 0) + 1
    return result

def detect_stalled(conn: sqlite3.Connection, now: float, threshold_sec: float = 1800.0) -> list:
    if threshold_sec <= 0:
        raise ValueError("threshold_sec must be positive")
    cur = conn.cursor()
    cur.execute("SELECT order_id, stage, at FROM events WHERE order_id IN (SELECT order_id FROM events GROUP BY order_id) ORDER BY order_id")
    rows = cur.fetchall()
    order_events = {}
    for oid, stage, at in rows:
        order_events.setdefault(oid, []).append((at, stage))
    stalled = []
    for oid, evts in order_events.items():
        evts.sort()
        last_at, last_stage = evts[-1]
        if last_stage in TERMINAL_STAGES:
            continue
        age = now - last_at
        if age >= threshold_sec:
            stalled.append({"order_id": oid, "stage": last_stage, "age_sec": round(age, 3)})
    stalled.sort(key=lambda x: (-x["age_sec"], x["order_id"]))
    return stalled

def pipeline_snapshot(conn: sqlite3.Connection, now: float) -> dict:
    cur = conn.cursor()
    cur.execute("SELECT order_id, stage, at FROM events")
    rows = cur.fetchall()
    order_events = {}
    for oid, stage, at in rows:
        order_events.setdefault(oid, []).append((at, stage))
    stages_set = set(STAGES)
    terminal_set = set(TERMINAL_STAGES)
    result = {}
    total_open = 0
    stalled_count = 0
    for oid in sorted(order_events.keys()):
        evts = sorted(order_events[oid])
        last_at, last_stage = evts[-1]
        if last_stage in terminal_set:
            continue
        total_open += 1
        stage_name = last_stage
        if stage_name not in result:
            result[stage_name] = {"open": 0, "oldest_age_sec": 0.0}
        result[stage_name]["open"] += 1
        age = now - last_at
        rounded_age = round(age, 3)
        if rounded_age > result[stage_name]["oldest_age_sec"]:
            result[stage_name]["oldest_age_sec"] = rounded_age
    stalled_orders = 0
    for stage_name, data in result.items():
        if data["oldest_age_sec"] >= 1800.0:
            stalled_orders += 1
    output = {"stages": {}, "total_open": total_open, "stalled_orders": stalled_orders}
    for stage_name in sorted(result.keys()):
        output["stages"][stage_name] = {"open": result[stage_name]["open"], "oldest_age_sec": result[stage_name]["oldest_age_sec"]}
    return output

class AlertStateMachine:
    def __init__(self, for_sec=60.0, cooldown_sec=300.0):
        if for_sec < 0 or cooldown_sec < 0:
            raise ValueError("for_sec and cooldown_sec must be non-negative")
        self.for_sec = for_sec
        self.cooldown_sec = cooldown_sec
        self._states = {}
        self._history = []

    def observe(self, name, value, threshold, now, labels=None):
        fp = f"{name}:{json.dumps(labels or {}, sort_keys=True, ensure_ascii=False, separators=(',', ':'))}"
        breach = value >= threshold
        state = self._states.get(fp, "OK")

        if breach:
            if state in ("OK", "RESOLVED"):
                self._states[fp] = "PENDING"
                self._history.append({"at": now, "fingerprint": fp, "state": "PENDING"})
                return "PENDING"
            elif state == "PENDING":
                if now - self._history[-1]["at"] >= self.for_sec:
                    self._states[fp] = "FIRING"
                    self._history.append({"at": now, "fingerprint": fp, "state": "FIRING"})
                    return "FIRING"
                else:
                    return "NOOP"
            elif state == "FIRING":
                if now - self._history[-1]["at"] >= self.cooldown_sec:
                    self._history.append({"at": now, "fingerprint": fp, "state": "FIRING"})
                    return "FIRING"
                else:
                    return "NOOP"
        else:
            if state in ("PENDING", "FIRING"):
                self._states[fp] = "RESOLVED"
                self._history.append({"at": now, "fingerprint": fp, "state": "RESOLVED"})
                return "RESOLVED"
            else:
                self._states[fp] = "OK"
                return "NOOP"

    def snapshot(self):
        result = {}
        for entry in self._history:
            fp = entry["fingerprint"]
            if fp not in result:
                result[fp] = {"state": entry["state"], "pending_since": None, "last_fired": None}
            result[fp]["state"] = entry["state"]
            if entry["state"] == "PENDING":
                result[fp]["pending_since"] = entry["at"]
            elif entry["state"] == "FIRING":
                result[fp]["last_fired"] = entry["at"]
        return dict(sorted(result.items()))

def dedupe_alerts(alerts, window_sec=300.0):
    if window_sec <= 0:
        raise ValueError("window_sec must be positive")
    sorted_alerts = sorted(alerts, key=lambda x: (x["at"], x["fingerprint"]))
    retained = []
    last_at_fp = {}
    for a in sorted_alerts:
        fp = a["fingerprint"]
        at = a["at"]
        if fp in last_at_fp:
            if at - last_at_fp[fp] < window_sec:
                continue
        retained.append(a)
        last_at_fp[fp] = at
    return retained
