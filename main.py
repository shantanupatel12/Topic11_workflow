"""python main.py                 run all demos and build the report
python main.py run RUN_ID      run the workflow (pauses at the approval gate)
python main.py approve RUN_ID  approve the gate, then use "run" again
Add --gemini to use the real model in the classify step.
"""

import argparse
import os
from pathlib import Path

from src.engine.engine import Store, run_workflow
from src.observability import demos
from src.report import make_report
from src.steps.steps import context, workflow

ROOT = Path(__file__).resolve().parent


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", nargs="?", choices=["run", "approve"])
    parser.add_argument("run_id", nargs="?")
    parser.add_argument("--file", default=str(ROOT / "inbox" / "invoice_messy.txt"))
    parser.add_argument("--state", default=str(ROOT / "state"))
    parser.add_argument("--gemini", action="store_true")
    options = parser.parse_args()
    if options.gemini:
        if not os.environ.get("GEMINI_API_KEY"):
            raise SystemExit("GEMINI_API_KEY is not set")
        os.environ["USE_GEMINI"] = "1"
    if options.action is None:
        if options.gemini:
            raise SystemExit("Use --gemini with: run RUN_ID. The demos use the stand-in.")
        results = demos.main()
        print("weakest step:", results["weakest"])
        make_report.main()
        return
    if not options.run_id:
        parser.error("RUN_ID is required")
    store = Store(Path(options.state))
    if options.action == "approve":
        store.approve(options.run_id, "review")
        print(f"approved review for {options.run_id}")
        return
    ctx = context(Path(options.state), Path(options.file))
    print("result:", run_workflow(options.run_id, workflow(), ctx, store))


if __name__ == "__main__":
    main()
