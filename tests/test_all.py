"""Tests for ordering, retries, approval, resume, idempotency, saga and metrics."""

from pathlib import Path

import pytest

from src.engine.engine import Step, Store, order, run_workflow
from src.idempotent.idempotent import Ledger
from src.observability.reliability import reliability
from src.steps.steps import context, workflow

DOC = Path(__file__).resolve().parents[1] / "inbox" / "invoice_messy.txt"


def go(tmp_path: Path, run_id: str, faults: dict | None = None, saga: bool = False) -> str:
    store = Store(tmp_path)
    store.approve(run_id, "review")
    return run_workflow(run_id, workflow(), context(tmp_path, DOC, faults), store, 0.0, saga)


def test_order_and_cycle() -> None:
    assert [s.id for s in order(workflow())[-1]] == ["archive", "notify"]
    with pytest.raises(ValueError):
        order([Step("a", dict, ["a"])])


def test_pauses_without_approval(tmp_path: Path) -> None:
    store = Store(tmp_path)
    assert run_workflow("r", workflow(), context(tmp_path, DOC), store) == "paused"
    assert Ledger(tmp_path).read() == {}


def test_reruns_make_no_duplicates(tmp_path: Path) -> None:
    for run_id in ("a", "a", "b"):
        assert go(tmp_path, run_id) == "done"
    assert len(Ledger(tmp_path).read()) == 3


def test_retry_then_dead_letter_and_resume(tmp_path: Path) -> None:
    assert go(tmp_path, "r", {"notify": 1.0}) == "failed"
    assert Store(tmp_path).get("r", "notify")[0] == "dead_letter"
    assert go(tmp_path, "r") == "done"


def test_saga_restores_ledger(tmp_path: Path) -> None:
    assert go(tmp_path, "r", {"notify": 1.0}, saga=True) == "failed"
    assert Ledger(tmp_path).read() == {}


def test_metrics() -> None:
    def event(run: str, status: str) -> dict:
        return {"run_id": run, "step": "s", "status": status, "duration_ms": 1.0}

    events = [event("1", "retry"), event("1", "ok"), event("2", "dead_letter")]
    assert reliability(events)["s"] == {"runs": 2, "success_rate": 0.5, "mean_attempts": 1.5,
                                        "p95_ms": 2.0, "dead_letters": 1}
