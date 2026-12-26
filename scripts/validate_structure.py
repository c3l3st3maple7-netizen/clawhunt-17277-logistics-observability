#!/usr/bin/env python3
"""Validate the Harbor task package structure, milestone DAG, telemetry, audit record and license notes."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = ["id", "name", "format", "difficulty", "task_type", "domain", "instruction",
            "milestones", "solution", "tests", "entrypoint", "grading"]
TELEMETRY_FIELDS = ("milestone_id", "timestamp", "started_at", "finished_at",
                    "wait_ms", "tokens_in", "tokens_out", "agent_turns")
DOC_FILES = ("instruction.md", "milestones.json", "solution/solve.sh", "tests/test_outputs.py",
             "scripts/run.sh", "docs/SOURCES.md", "docs/PROVENANCE.md", "docs/reproduce.md",
             "docs/design.md", "docs/milestones.md", "docs/audit_record.json",
             "docs/mutation_report.json", "docs/run-telemetry.jsonl", "LICENSE",
             "environment/Dockerfile", "environment/requirements.txt", ".github/workflows/ci.yml",
             "starter/app/__init__.py", "starter/app/dispatch_observability.py")


def main() -> int:
    errors: list[str] = []
    meta = yaml.safe_load((ROOT / "task.yaml").read_text(encoding="utf-8"))
    for key in REQUIRED:
        if key not in meta:
            errors.append(f"task.yaml missing key: {key}")
    if meta.get("format") != "harbor":
        errors.append("format must be harbor")
    for key in ("instruction", "milestones", "solution", "tests", "entrypoint"):
        if not (ROOT / str(meta.get(key, ""))).exists():
            errors.append(f"referenced file missing: {meta.get(key)}")
    if len((ROOT / "instruction.md").read_text(encoding="utf-8")) < 1200:
        errors.append("instruction.md shorter than 1200 chars")
    for rel in DOC_FILES:
        if not (ROOT / rel).exists():
            errors.append(f"required file missing: {rel}")

    ms = json.loads((ROOT / "milestones.json").read_text(encoding="utf-8"))
    nodes = ms.get("milestones", [])
    ids = [n["id"] for n in nodes]
    if len(nodes) < 5:
        errors.append("fewer than 5 milestones")
    if len(set(ids)) != len(ids):
        errors.append("duplicate milestone ids")
    graph = {n["id"]: list(n.get("depends_on", [])) for n in nodes}
    for n in nodes:
        if not n.get("checkpoint"):
            errors.append(f"{n['id']} missing checkpoint")
        if not n.get("check") or not n.get("est_minutes"):
            errors.append(f"{n['id']} missing check command or estimate")
        for dep in graph[n["id"]]:
            if dep not in graph:
                errors.append(f"{n['id']} depends on unknown {dep}")
    indeg = {k: len([d for d in v if d in graph]) for k, v in graph.items()}
    rev: dict[str, list[str]] = {k: [] for k in graph}
    for k, deps in graph.items():
        for d in deps:
            if d in rev:
                rev[d].append(k)
    queue = [k for k, v in indeg.items() if v == 0]
    seen = 0
    while queue:
        cur = queue.pop()
        seen += 1
        for nxt in rev[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)
    if seen != len(graph):
        errors.append("milestone DAG has a cycle")
    edges = sum(len([d for d in v if d in graph]) for v in graph.values())
    if edges < 6:
        errors.append("fewer than 6 dependency edges")
    tele = ms.get("telemetry", {})
    fields = set(tele.get("fields", []))
    if not set(TELEMETRY_FIELDS) <= fields:
        errors.append("telemetry fields missing one of the 8 required fields")
    graph_doc = (ROOT / "docs" / "milestones.md").read_text(encoding="utf-8")
    if "mermaid" not in graph_doc.lower():
        errors.append("docs/milestones.md missing mermaid dependency graph")
    for mid in ids:
        if mid not in graph_doc:
            errors.append(f"docs/milestones.md missing milestone {mid}")

    for rel in ("scripts/run.sh", "scripts/validate_structure.py", "scripts/mutation_check.py",
                "scripts/audit_check.py", "scripts/run_telemetry.py"):
        mode = os.stat(ROOT / rel).st_mode & 0o777
        if mode != 0o755:
            errors.append(f"{rel} mode {oct(mode)} != 0o755")
    if not os.access(ROOT / "solution" / "solve.sh", os.X_OK):
        errors.append("solution/solve.sh not executable")

    sources = (ROOT / "docs" / "SOURCES.md").read_text(encoding="utf-8")
    for kw in ("原创", "AI 训练", "授权", "许可", "不含任何真实生产数据"):
        if kw not in sources:
            errors.append(f"SOURCES.md missing keyword: {kw}")
    if "MIT License" not in (ROOT / "LICENSE").read_text(encoding="utf-8"):
        errors.append("LICENSE is not the MIT License text")
    if "17277" not in (ROOT / "docs" / "PROVENANCE.md").read_text(encoding="utf-8"):
        errors.append("docs/PROVENANCE.md missing task id")

    reqs = (ROOT / "environment" / "requirements.txt").read_text(encoding="utf-8")
    for pkg in ("pytest==", "PyYAML==", "ruff==", "mypy=="):
        if pkg not in reqs:
            errors.append(f"environment/requirements.txt missing {pkg}")
    if "FROM python:3.12" not in (ROOT / "environment" / "Dockerfile").read_text(encoding="utf-8"):
        errors.append("environment/Dockerfile must be FROM python:3.12")
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    if "scripts/run.sh" not in ci or "scripts/audit_check.py" not in ci:
        errors.append(".github/workflows/ci.yml missing gate steps")

    mut = json.loads((ROOT / "docs" / "mutation_report.json").read_text(encoding="utf-8"))
    if not (mut.get("mutants", 0) >= 5 and mut.get("killed") == mut.get("mutants")
            and mut.get("kill_rate") == 1.0 and all(r.get("status") == "killed" for r in mut.get("results", []))):
        errors.append("mutation_report.json does not show all mutants killed")

    audit = json.loads((ROOT / "docs" / "audit_record.json").read_text(encoding="utf-8"))
    trial = audit.get("model_trial", {})
    if trial.get("status") != "completed":
        errors.append("audit_record.json model_trial status is not completed")
    if trial.get("model") in (None, "", "to-be-recorded-before-delivery"):
        errors.append("audit_record.json model_trial model not recorded")
    if not (isinstance(trial.get("tokens_in"), int) and trial["tokens_in"] > 0
            and isinstance(trial.get("tokens_out"), int) and trial["tokens_out"] > 0):
        errors.append("audit_record.json model_trial token usage missing")
    anti = audit.get("anti_cheat", {})
    if anti.get("status") != "passed" or len(anti.get("checks", [])) < 4 or \
            not all(c.get("passed") is True for c in anti.get("checks", [])):
        errors.append("audit_record.json anti_cheat is not passed")

    tele_path = ROOT / "docs" / "run-telemetry.jsonl"
    rows = [json.loads(line) for line in tele_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if {str(r.get("milestone_id")) for r in rows} != set(ids):
        errors.append("run-telemetry.jsonl does not have one row per milestone")
    for row in rows:
        for field in TELEMETRY_FIELDS:
            if field not in row:
                errors.append(f"run-telemetry.jsonl {row.get('milestone_id')} missing {field}")
        if not (isinstance(row.get("wait_ms"), (int, float)) and isinstance(row.get("tokens_in"), int)
                and isinstance(row.get("tokens_out"), int) and isinstance(row.get("agent_turns"), int)):
            errors.append(f"run-telemetry.jsonl {row.get('milestone_id')} has wrong field types")

    for rel in ("docs/test-results.txt", "docs/reproduce.md", "README.md"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        for prefix in ("workspace", "home", "Users"):
            if ("/" + prefix + "/") in text:
                errors.append(f"{rel} contains an absolute path prefix")

    if errors:
        print(json.dumps({"ok": False, "errors": errors}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps({
        "ok": True, "task_id": str(meta["id"]), "milestones": len(nodes), "dag_edges": edges,
        "acyclic": True, "mutants": mut.get("mutants"), "model_trial": trial.get("model"),
        "checks": list(DOC_FILES),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
