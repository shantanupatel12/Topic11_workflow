"""Task 4: per-step success rate, mean attempts, p95 duration and dead letters."""

import json
import math
from pathlib import Path


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


def reliability(events: list[dict]) -> dict[str, dict]:
    runs: dict[tuple[str, str], list[dict]] = {}
    for event in events:
        if event["status"] in {"ok", "retry", "dead_letter"}:
            runs.setdefault((event["step"], event["run_id"]), []).append(event)
    table: dict[str, dict] = {}
    for step in dict.fromkeys(step for step, _ in runs):
        groups = [g for (s, _), g in runs.items() if s == step]
        times = sorted(sum(e["duration_ms"] for e in g) for g in groups)
        dead = sum(g[-1]["status"] == "dead_letter" for g in groups)
        table[step] = {
            "runs": len(groups),
            "success_rate": round(1 - dead / len(groups), 3),
            "mean_attempts": round(sum(len(g) for g in groups) / len(groups), 2),
            "p95_ms": round(times[math.ceil(0.95 * len(times)) - 1], 2),
            "dead_letters": dead,
        }
    return table


def weakest(table: dict[str, dict]) -> str:
    return min(table, key=lambda s: (table[s]["success_rate"], -table[s]["mean_attempts"]))
