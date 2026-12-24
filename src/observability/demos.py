"""Produces the evidence: crash and resume, double run, approval, saga and 30 runs."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from src.engine.engine import Store, run_workflow
from src.idempotent.idempotent import Ledger
from src.observability.reliability import load, reliability, weakest
from src.steps.steps import context, workflow

ROOT = Path(__file__).resolve().parents[2]
CLEAN = ROOT / "inbox" / "invoice_clean.txt"
MESSY = ROOT / "inbox" / "invoice_messy.txt"
FAULTS = {"ingest": 0.05, "classify": 0.2, "post": 0.15, "archive": 0.1, "notify": 0.55}


def cli(state: Path, *args: str) -> str:
    done = subprocess.run([sys.executable, "-B", "main.py", *args, "--state", str(state)],
                          cwd=ROOT, capture_output=True, text=True, timeout=120)
    return f"$ python main.py {' '.join(args)}\n{done.stdout}{done.stderr}"


def save(name: str, content: str) -> None:
    (ROOT / "evidence" / name).write_text(content, "utf-8")


def show_ledger(state: Path) -> str:
    ledger = Ledger(state).read()
    return f"side_effects.json ({len(ledger)} effects):\n{json.dumps(ledger, indent=2)}\n"


def crash_and_resume(state: Path) -> None:
    """Start a real process, kill it after 'classify' is saved, then run it again."""
    command = [sys.executable, "-B", "main.py", "run", "crash-1", "--state", str(state)]
    process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, text=True,
                               env={**os.environ, "HANG_AFTER": "classify"})
    seen = []
    for line in process.stdout:
        seen.append(line)
        if "[hang]" in line:
            break
    process.kill()
    process.wait()
    text = "$ python main.py run crash-1\n" + "".join(seen)
    text += f"--- process KILLED (return code {process.returncode}) ---\n\n"
    text += cli(state, "run", "crash-1")
    save("crash_resume.txt", text)


def approval_and_double_run(state: Path) -> None:
    text = cli(state, "run", "inv-1") + "\n" + cli(state, "approve", "inv-1") + "\n"
    text += cli(state, "run", "inv-1")
    save("approval.txt", text)
    first = show_ledger(state)
    second_run = cli(state, "run", "inv-1")
    new_id = cli(state, "approve", "inv-2") + cli(state, "run", "inv-2")
    save("double_run.txt", f"AFTER FIRST RUN\n{first}\nSECOND RUN, SAME run_id\n{second_run}\n"
                           f"SAME DOCUMENT, NEW run_id\n{new_id}\n"
                           f"AFTER ALL RUNS\n{show_ledger(state)}")


def saga(state: Path) -> None:
    store = Store(state)
    out = StringIO()
    with redirect_stdout(out):
        store.approve("earlier", "review")
        run_workflow("earlier", workflow(), context(state, CLEAN), store)
        before = Ledger(state).read()
        store.approve("saga-1", "review")
        result = run_workflow("saga-1", workflow(), context(state, MESSY, {"notify": 1.0}),
                              store, backoff=0.01, saga=True)
    store.db.close()
    after = Ledger(state).read()
    save("saga.txt", f"{out.getvalue()}result: {result}\nledger before saga run: {len(before)} "
                     f"effects\nledger after compensation: {len(after)} effects\n"
                     f"identical to prior state: {before == after}\n")


def thirty_runs(folder: Path, notify_retries: int) -> list[dict]:
    store = Store(folder)
    with redirect_stdout(StringIO()):
        for number in range(1, 31):
            run_id = f"run-{number:02}"
            document = folder / f"doc{number}.txt"
            document.write_text(MESSY.read_text("utf-8") + f"ref {number}\n", "utf-8")
            store.approve(run_id, "review")  # batch test: approval given in advance
            run_workflow(run_id, workflow(notify_retries),
                         context(folder, document, FAULTS), store, backoff=0.01)
    store.db.close()
    return load(store.events)


def main() -> dict:
    for name in ("evidence", "results", "traces"):
        (ROOT / name).mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
        base = Path(temporary)
        crash_and_resume(base / "crash")
        approval_and_double_run(base / "approval")
        saga(base / "saga")
        results = {}
        for label, retries, name in (("before", 1, "events.jsonl"),
                                     ("after", 4, "events_after_fix.jsonl")):
            events = thirty_runs(base / label, retries)
            shutil.copy(base / label / "events.jsonl", ROOT / name)
            results[label] = reliability(events)
            if label == "before":
                for run in ("run-01", "run-02", "run-03"):
                    trace = [e for e in events if e["run_id"] == run]
                    (ROOT / "traces" / f"{run}.json").write_text(json.dumps(trace, indent=2),
                                                                 "utf-8")
        results["weakest"] = weakest(results["before"])
    (ROOT / "results" / "reliability.json").write_text(json.dumps(results, indent=2), "utf-8")
    return results
