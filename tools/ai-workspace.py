"""Read-only project context routing and validation. No commands are executed."""

import argparse
import json
import os
from pathlib import Path
import sys
import tomllib


def local_path(root, value):
    path = Path(value).expanduser()
    return path if path.is_absolute() else root / path


def inspect(root, task="general", required=(), codex_home=None):
    root = Path(root).resolve()
    home = Path(codex_home or os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    errors = []
    report = {"project_root": root.as_posix(), "task": task}
    try:
        profile = json.loads((root / "docs/project-context.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {**report, "environment": "fail", "errors": [str(exc)]}, 1
    if not isinstance(profile, dict):
        return {**report, "environment": "fail", "errors": ["Profile must be an object"]}, 1
    if profile.get("schema_version") != 1:
        errors.append("Unsupported schema_version")
    if not isinstance(profile.get("project"), str) or not profile["project"].strip():
        errors.append("Missing project name")

    decisions = profile.get("decisions", [])
    if not isinstance(decisions, list):
        errors.append("decisions must be a list")
        decisions = []
    seen = set()
    pending = []
    for decision in decisions:
        if not isinstance(decision, dict):
            errors.append("Decision must be an object")
            continue
        key = decision.get("id")
        if not isinstance(key, str) or not key.strip():
            errors.append("Missing decision id")
            continue
        if key in seen:
            errors.append(f"Duplicate decision: {key}")
        seen.add(key)
        if decision.get("status") == "pending":
            pending.append({"id": key, "question": decision.get("question")})
            if decision.get("value") is not None or not decision.get("question"):
                errors.append(f"Pending decision needs null value and a question: {key}")
        elif decision.get("status") == "confirmed":
            source = decision.get("source")
            if not decision.get("value") or not isinstance(source, dict):
                errors.append(f"Confirmed decision needs value and source: {key}")
                continue
            if source.get("kind") not in ("user", "code", "document") or not source.get("reference"):
                errors.append(f"Invalid source: {key}")
            if not decision.get("scope") or not decision.get("date"):
                errors.append(f"Missing scope/date: {key}")
        else:
            errors.append(f"Invalid decision status: {key}")

    references = profile.get("references", {})
    if not isinstance(references, dict):
        errors.append("references must be an object")
        references = {}
    for key, value in references.items():
        if not isinstance(value, str) or not local_path(root, value).exists():
            errors.append(f"Missing reference: {key}: {value}")

    routes = profile.get("routes", {})
    if not isinstance(routes, dict):
        errors.append("routes must be an object")
        routes = {}
    if "general" not in routes or task not in routes:
        errors.append(f"Missing general or requested route: {task}")
    for name, route in routes.items():
        if not isinstance(route, dict):
            errors.append(f"Route must be an object: {name}")
            continue
        for field in ("read", "checks"):
            if not isinstance(route.get(field), list):
                errors.append(f"Route {name} needs {field} list")
        for key in route.get("read", []) if isinstance(route.get("read"), list) else []:
            if not isinstance(key, str) or key not in references:
                errors.append(f"Unknown reference in {name}: {key}")

    limit = 32768
    config = home / "config.toml"
    try:
        if config.exists():
            limit = tomllib.loads(config.read_text(encoding="utf-8")).get("project_doc_max_bytes", limit)
        if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
            raise ValueError("project_doc_max_bytes must be a positive integer")
    except (OSError, ValueError) as exc:
        errors.append(f"Invalid Codex config: {exc}")
        limit = 32768
    instructions = []
    # This command audits the repository-root entry, not nested-directory overrides.
    for directory in (home, root):
        for name in ("AGENTS.override.md", "AGENTS.md"):
            path = directory / name
            if path.is_file() and path.stat().st_size:
                instructions.append({"path": path.as_posix(), "bytes": path.stat().st_size})
                break
        else:
            errors.append(f"Missing instruction entry: {directory}")
    total = sum(item["bytes"] for item in instructions) + max(0, len(instructions) - 1) * 2
    if total > limit:
        errors.append(f"Instruction chain exceeds loading limit: {total} > {limit}")

    selected = []
    checks = []
    for name in dict.fromkeys(("general", task)):
        route = routes.get(name)
        if not isinstance(route, dict):
            continue
        for key in route.get("read", []) if isinstance(route.get("read"), list) else []:
            if isinstance(key, str) and key in references and key not in selected:
                selected.append(key)
        if isinstance(route.get("checks"), list):
            checks.extend(route["checks"])
    pending_ids = {item["id"] for item in pending}
    missing = [key for key in required if key not in seen or key in pending_ids]
    report.update({
        "project": profile.get("project"),
        "environment": "fail" if errors else "pass",
        "brief": "needs_input" if pending else "ready",
        "decisions": decisions,
        "pending_decisions": pending,
        "required_decisions_unresolved": missing,
        "instructions": {"files": instructions, "bytes": total, "limit": limit},
        "read": [{"id": key, "path": local_path(root, references[key]).as_posix()} for key in selected],
        "checks_to_select": checks,
        "errors": errors,
        "limits": "Root entry and context integrity only; commands are not executed. No game-quality verdict.",
    })
    return report, 1 if errors else 2 if missing else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--task", default="general")
    parser.add_argument("--require", action="append", default=[], metavar="DECISION_ID")
    args = parser.parse_args()
    result, code = inspect(args.project, args.task, args.require)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
