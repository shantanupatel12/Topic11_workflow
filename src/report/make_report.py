"""Builds docs/Topic11_Project_Report.pdf from the measured results."""

import json
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

ROOT = Path(__file__).resolve().parents[2]
STYLES = getSampleStyleSheet()
JUSTIFY = [
    ["Step", "Type", "Why"],
    ["ingest", "Rule", "Reading a file has one correct result"],
    ["validate", "Rule", "Length can be asserted exactly"],
    ["classify", "Agent", "Messy free text; a regex breaks when wording changes. Output is "
                          "checked by a rule"],
    ["check_amount", "Rule", "A numeric limit, exact and auditable"],
    ["review", "Human", "Payment is hard to reverse"],
    ["post", "Rule", "Writes money records; must be exact and happen once"],
    ["archive", "Rule", "Fixed destination"],
    ["notify", "Rule", "Fixed message to a fixed recipient"],
]
NEVER = (
    "Posting to the ledger, checking the amount limit, creating idempotency keys and recording "
    "approval should never be agentic. Each has an exact correct answer, a failure is costly or "
    "hard to reverse, and an auditor must be able to repeat the decision and get the same "
    "result. A model may propose what a document says, but code and a person decide whether "
    "money moves."
)


def text(value: object, style: str = "BodyText") -> Paragraph:
    safe = str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return Paragraph(safe, STYLES[style])


def table(rows: list[list]) -> Table:
    grid = Table([[text(c) for c in row] for row in rows], repeatRows=1)
    grid.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                              ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                              ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return grid


def metrics(data: dict) -> Table:
    keys = ["runs", "success_rate", "mean_attempts", "p95_ms", "dead_letters"]
    return table([["Step", *keys]] + [[s, *(v[k] for k in keys)] for s, v in data.items()])


def main() -> None:
    data = json.loads((ROOT / "results" / "reliability.json").read_text("utf-8"))
    weak = data["weakest"]
    before, after = data["before"][weak], data["after"].get(weak)
    reflection = (ROOT / "README.md").read_text("utf-8").split("## Reflection")[1]
    story = [
        text("Executable Workflow Automation", "Title"), text("Topic 11 Project Report"),
        text("1. Process", "Heading2"),
        text("Invoice intake: ingest, validate, classify, check_amount, review (approval), "
             "post, then archive and notify in parallel."),
        table([["Folder in src", "Purpose"], ["engine", "DAG, retries, state, approval, saga"],
               ["idempotent", "Keys and side-effect ledger"],
               ["steps", "Workflow and the agent step"],
               ["observability", "Demos and reliability"], ["report", "This report"]]),
        text("2. Rule or agent", "Heading2"), table(JUSTIFY),
        text("In the recorded runs the classify step used a regular-expression stand-in, not a "
             "model, so they show the engine's behaviour and say nothing about model accuracy."),
        text("3. Evidence", "Heading2"),
        table([["File in evidence", "Shows"], ["crash_resume.txt", "Process killed and resumed"],
               ["double_run.txt", "No duplicate side effects"],
               ["approval.txt", "Pause, approval, resume"],
               ["saga.txt", "Compensation restores the ledger"],
               ["test_results.txt", "pytest output"]]),
        text("4. Reliability over 30 runs, before the fix", "Heading2"),
        text("Failures were induced with fixed probabilities (ingest 0.05, classify 0.2, post "
             "0.15, archive 0.1, notify 0.55), reproducible from the run id. Backoff was "
             "shortened to 0.01 s. A step is not reached if an earlier one dead-letters."),
        metrics(data["before"]),
        text("5. Weakest step and fix", "Heading2"),
        text(f"Weakest step: {weak}. Fix: notify retries raised from 1 to 4. Success rate "
             f"{before['success_rate']} to {after['success_rate']}; dead letters "
             f"{before['dead_letters']} to {after['dead_letters']}. This helps with temporary "
             "failures only. A permanent fault would still dead-letter."),
        metrics(data["after"]),
        text("6. Steps that should never be agentic", "Heading2"), text(NEVER),
        text("7. Reflection and limitations", "Heading2"),
        *[text(p) for p in reflection.split("\n\n") if p.strip()],
    ]
    (ROOT / "docs").mkdir(exist_ok=True)
    SimpleDocTemplate(str(ROOT / "docs" / "Topic11_Project_Report.pdf")).build(story)
    print("wrote docs/Topic11_Project_Report.pdf")


if __name__ == "__main__":
    main()
