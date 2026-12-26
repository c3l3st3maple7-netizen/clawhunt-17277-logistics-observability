#!/usr/bin/env python3
"""Mutation testing: apply semantic mutants to the reference module and require every one to be killed."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TASK_ROOT = Path(__file__).resolve().parents[1]
MODULE = "app/dispatch_observability.py"
MUTANTS = [
    [
        "stalled_boundary_strict",
        "if age >= threshold_sec:",
        "if age > threshold_sec:"
    ],
    [
        "pending_boundary_strict",
        "if now - float(st[\"pending_since\"]) >= self.for_sec:",
        "if now - float(st[\"pending_since\"]) > self.for_sec:"
    ],
    [
        "dedupe_window_inclusive",
        "if last is not None and at - last < window_sec:",
        "if last is not None and at - last <= window_sec:"
    ],
    [
        "histogram_boundary_exclusive",
        "idx = bisect.bisect_left(numeric, float(value))",
        "idx = bisect.bisect_right(numeric, float(value))"
    ],
    [
        "timeline_tie_rank_reversed",
        "ordered = sorted(rows, key=lambda r: (float(r[2]), STAGE_RANK[str(r[1])], str(r[0])))",
        "ordered = sorted(rows, key=lambda r: (float(r[2]), -STAGE_RANK[str(r[1])], str(r[0])))"
    ],
    [
        "out_of_order_detection_disabled",
        "if current < max_seen:\n            out_of_order = True",
        "if current < max_seen and False:\n            out_of_order = True"
    ],
    [
        "cooldown_ignored",
        "if now - float(st[\"last_fired\"]) >= self.cooldown_sec:",
        "if now - float(st[\"last_fired\"]) >= 0:"
    ],
    [
        "percentile_nearest_rank",
        "value = sorted_samples[lo] + (sorted_samples[hi] - sorted_samples[lo]) * (rank - lo)",
        "value = sorted_samples[lo]"
    ],
]


def main() -> int:
    workdir = Path(sys.argv[1]).resolve()
    source = (workdir / MODULE).read_text(encoding="utf-8")
    killed = 0
    results = []
    for label, old, new in MUTANTS:
        if source.count(old) != 1:
            results.append({"label": label, "status": "invalid", "reason": "pattern not unique"})
            continue
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "work"
            shutil.copytree(workdir, copy)
            (copy / MODULE).write_text(source.replace(old, new, 1), encoding="utf-8")
            env = dict(os.environ)
            env["HARBOR_WORKDIR"] = str(copy)
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", "tests/test_outputs.py", "-q", "-p", "no:cacheprovider"],
                cwd=TASK_ROOT, env=env, capture_output=True, text=True,
            )
            is_killed = proc.returncode != 0
            killed += int(is_killed)
            results.append({"label": label, "status": "killed" if is_killed else "survived",
                            "returncode": proc.returncode})
    total = len(MUTANTS)
    report = {"mutants": total, "killed": killed, "kill_rate": round(killed / total, 3), "results": results}
    out = TASK_ROOT / "docs" / "mutation_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 0 if killed == total else 1


if __name__ == "__main__":
    sys.exit(main())
