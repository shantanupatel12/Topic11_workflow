"""Task 1: a DAG engine with persisted state, retries, approval gate and saga."""

import json
import os
import sqlite3
import time
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Step:
    id: str
    handler: Callable[[dict], dict]
    depends_on: list[str] = field(default_factory=list)
    retries: int = 2
    requires_approval: bool = False
    compensate: Callable[[dict], None] | None = None


class Store:
    """Run state in SQLite and one JSON event per step transition."""

    def __init__(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(folder / "runs.db")
        self.db.execute("CREATE TABLE IF NOT EXISTS step_state(run_id TEXT, step TEXT, "
                        "status TEXT, output TEXT, attempts INT, PRIMARY KEY(run_id, step))")
        self.db.execute("CREATE TABLE IF NOT EXISTS approvals(run_id TEXT, step TEXT, "
                        "PRIMARY KEY(run_id, step))")
        self.events = folder / "events.jsonl"

    def get(self, run_id: str, step: str) -> tuple[str | None, dict]:
        row = self.db.execute("SELECT status, output FROM step_state WHERE run_id=? AND step=?",
                              (run_id, step)).fetchone()
        return (row[0], json.loads(row[1])) if row else (None, {})

    def put(self, run_id: str, step: str, status: str, output: dict, attempts: int) -> None:
        self.db.execute("REPLACE INTO step_state VALUES (?,?,?,?,?)",
                        (run_id, step, status, json.dumps(output), attempts))
        self.db.commit()

    def approve(self, run_id: str, step: str) -> None:
        self.db.execute("REPLACE INTO approvals VALUES (?,?)", (run_id, step))
        self.db.commit()

    def approved(self, run_id: str, step: str) -> bool:
        return self.db.execute("SELECT 1 FROM approvals WHERE run_id=? AND step=?",
                               (run_id, step)).fetchone() is not None

    def emit(self, run_id: str, step: str, status: str, attempt: int = 0,
             duration_ms: float = 0.0, key: str | None = None) -> None:
        event = {"ts": round(time.time(), 3), "run_id": run_id, "step": step, "status": status,
                 "attempt": attempt, "duration_ms": round(duration_ms, 2),
                 "idempotency_key": key}
        with open(self.events, "a", encoding="utf-8") as out:
            out.write(json.dumps(event) + "\n")


def order(steps: list[Step]) -> list[list[Step]]:
    """Group steps into levels; steps in one level do not depend on each other."""
    done: set[str] = set()
    levels = []
    while len(done) < len(steps):
        ready = [s for s in steps if s.id not in done and set(s.depends_on) <= done]
        if not ready:
            raise ValueError("cycle or missing dependency")
        levels.append(ready)
        done |= {s.id for s in ready}
    return levels


def attempt_step(step: Step, ctx: dict, backoff: float) -> tuple[bool, dict, list[tuple]]:
    """Run one handler with retries. Runs in a worker thread, so it writes no state."""
    log = []
    for attempt in range(1, step.retries + 2):
        started = time.perf_counter()
        try:
            result = step.handler({**ctx, "attempt": attempt})
            log.append(("ok", attempt, (time.perf_counter() - started) * 1000))
            return True, result, log
        except Exception as exc:
            took = (time.perf_counter() - started) * 1000
            if attempt > step.retries:
                log.append(("dead_letter", attempt, took))
                return False, {"error": traceback.format_exc()[-400:]}, log
            log.append(("retry", attempt, took))
            print(f"[retry] {step.id} attempt {attempt}: {exc}")
            time.sleep(backoff * 2 ** attempt)
    raise AssertionError("unreachable")


def run_workflow(run_id: str, steps: list[Step], ctx: dict, store: Store,
                 backoff: float = 0.5, saga: bool = False) -> str:
    """Return "done", "paused" or "failed". Completed steps of this run_id are skipped."""
    ctx["run_id"] = run_id
    for level in order(steps):
        ready, paused = [], False
        for step in level:
            status, output = store.get(run_id, step.id)
            if status == "done":
                ctx[step.id] = output
                store.emit(run_id, step.id, "skipped")
                print(f"[skip] {step.id} already done")
            elif step.requires_approval and not store.approved(run_id, step.id):
                store.put(run_id, step.id, "awaiting_approval", {}, 0)
                store.emit(run_id, step.id, "awaiting_approval")
                print(f"[pause] {step.id} awaiting approval")
                paused = True
            else:
                ready.append(step)
        failed = False
        with ThreadPoolExecutor(max_workers=max(len(ready), 1)) as pool:
            running = {}
            for step in ready:
                store.emit(run_id, step.id, "started")
                running[pool.submit(attempt_step, step, dict(ctx), backoff)] = step
            for future in as_completed(running):
                step = running[future]
                ok, output, log = future.result()
                key = output.get("key")
                for status, attempt, took in log:
                    store.emit(run_id, step.id, status, attempt, took, key)
                store.put(run_id, step.id, "done" if ok else "dead_letter", output, log[-1][1])
                if ok:
                    ctx[step.id] = output
                    print(f"[ok] {step.id} attempt {log[-1][1]}", flush=True)
                else:
                    failed = True
                    print(f"[dead-letter] {step.id} after {log[-1][1]} attempts", flush=True)
                if os.environ.get("HANG_AFTER") == step.id:  # lets the demo kill us here
                    print("[hang] waiting to be killed", flush=True)
                    time.sleep(60)
        if failed:
            if saga:
                compensate(run_id, steps, ctx, store)
            return "failed"
        if paused:
            return "paused"
    return "done"


def compensate(run_id: str, steps: list[Step], ctx: dict, store: Store) -> None:
    """Undo completed side effects in reverse dependency order."""
    for level in reversed(order(steps)):
        for step in reversed(level):
            if step.compensate and store.get(run_id, step.id)[0] == "done":
                step.compensate(ctx)
                store.put(run_id, step.id, "compensated", {}, 0)
                store.emit(run_id, step.id, "compensated")
                print(f"[undo] {step.id}")
