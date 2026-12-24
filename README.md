# Topic 11: Executable workflow automation

An invoice intake workflow with a small DAG engine, retries, resume, an approval gate, idempotent writes and compensation.

## Setup (Windows)

```
python -m pip install -r requirements.txt
```

## Run

| Task | Command |
|---|---|
| All demos, 30-run analysis and report | `python main.py` |
| Run until the approval gate | `python main.py run demo-1` |
| Approve, then resume | `python main.py approve demo-1`, then `python main.py run demo-1` |
| Use Gemini in the agent step | set `$env:GEMINI_API_KEY`, then `python main.py run demo-2 --gemini` |
| Tests | `python -m pytest -v` |

Outputs: `events.jsonl`, `events_after_fix.jsonl`, `evidence/`, `results/`, `traces/`, `docs/`. Manual runs keep their state in `state/`.

The demos use a regular-expression stand-in for the agent step, not an AI model. The Gemini path has not been tested.

## Reflection

Most of this process does not need an agent. Reading a file, checking a limit and writing a record each have one correct answer, so ordinary code is cheaper and easier to test. Only reading a messy invoice calls for judgement. Even there, code checks that the label is allowed and that the total really appears in the document.

The engine saves each result as soon as a step finishes. After a kill, the same run id skips completed steps. A step that was running when the process died runs again, which is why saving state is not enough on its own. Every write also has a key built from the input document, so repeating it overwrites the same effect instead of creating another one.

The approval is stored in the database, so the program can stop and a person can approve later. Retries handle temporary failures. When they run out, the step is marked as a dead letter, and the optional saga removes the effects that this run created, newest first.

The limits are important. Failures in the thirty runs were induced, so the success rates show how the engine behaves and not how a real service would. Raising the retry count would not repair a permanent fault. The ledger uses a file and a lock that protects only one process, so two machines could not safely share it. A real payment system would need a unique key enforced by the database or by the payment service. With more time I would test the model on many varied documents and add a timeout to every step.
