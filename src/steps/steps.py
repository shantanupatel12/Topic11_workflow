"""Task 3: the invoice intake workflow. One agent step, one approval gate."""

import hashlib
import json
import os
import random
import re
import time
from pathlib import Path

from src.engine.engine import Step
from src.idempotent.idempotent import Ledger
from src.steps.model import gemini, rule_stand_in
from src.steps.runtime import Agent

WRITERS = ("post", "archive", "notify")


def fault(ctx: dict, step: str) -> None:
    """Induced failure, reproducible from the run id, step and attempt number."""
    chance = ctx.get("faults", {}).get(step, 0.0)
    if random.Random(f"{ctx['run_id']}|{step}|{ctx['attempt']}").random() < chance:
        raise ConnectionError(f"induced failure in {step}")


def ingest(ctx: dict) -> dict:
    fault(ctx, "ingest")
    return {"text": Path(ctx["path"]).read_text("utf-8")}


def validate(ctx: dict) -> dict:
    fault(ctx, "validate")
    if len(ctx["ingest"]["text"].strip()) <= 20:
        raise ValueError("document too short")
    return {"ok": True}


def classify(ctx: dict) -> dict:
    """The only agent step: free text needs judgement. Its answer is checked by rules."""
    fault(ctx, "classify")
    text = ctx["ingest"]["text"]
    model = gemini if ctx.get("use_llm") else rule_stand_in
    role = ('Classify the document as "invoice" or "other" and extract the total amount. '
            'In your final action, "answer" must be a JSON string: '
            '{"label": "...", "total": number}.')
    result = Agent({}, role, model, max_steps=3, fixes=False).run(text[:3000])
    data = json.loads(result["answer"].replace("'", '"'))
    label, total = str(data["label"]), float(data["total"])
    found = {float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}
    if label not in {"invoice", "other"} or (label == "invoice" and total not in found):
        raise ValueError("answer failed the rule check")
    return {"label": label, "total": total}


def check_amount(ctx: dict) -> dict:
    fault(ctx, "check_amount")
    info = ctx["classify"]
    return {"payable": info["label"] == "invoice" and 0 < info["total"] <= 100000}


def review(ctx: dict) -> dict:
    return {"reviewed": True}


def payload(ctx: dict) -> dict:
    """Built from the input document only, never from time or model wording."""
    return {"document": hashlib.sha256(ctx["ingest"]["text"].encode()).hexdigest()}


def writer(name: str):
    def handler(ctx: dict) -> dict:
        fault(ctx, name)
        time.sleep(0.005)
        if not ctx["check_amount"]["payable"]:
            return {"skipped": True, "reason": "not payable"}
        content = {"total": ctx["classify"]["total"]}
        return Ledger(Path(ctx["state"])).once(name, payload(ctx), content, ctx["run_id"])

    def undo(ctx: dict) -> None:
        Ledger(Path(ctx["state"])).undo(name, payload(ctx), ctx["run_id"])

    return handler, undo


def workflow(notify_retries: int = 1) -> list[Step]:
    post, undo_post = writer("post")
    archive, undo_archive = writer("archive")
    notify, undo_notify = writer("notify")
    return [
        Step("ingest", ingest),
        Step("validate", validate, ["ingest"]),
        Step("classify", classify, ["validate"], retries=1),
        Step("check_amount", check_amount, ["classify"]),
        Step("review", review, ["check_amount"], requires_approval=True),
        Step("post", post, ["review"], compensate=undo_post),
        # archive and notify do not depend on each other, so they run in parallel
        Step("archive", archive, ["post"], compensate=undo_archive),
        Step("notify", notify, ["post"], retries=notify_retries, compensate=undo_notify),
    ]


def context(state: Path, document: Path, faults: dict | None = None) -> dict:
    use_llm = os.environ.get("USE_GEMINI") == "1"
    return {"state": str(state), "path": str(document), "faults": faults or {},
            "use_llm": use_llm}
