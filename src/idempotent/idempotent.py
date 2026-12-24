"""Task 2: every side effect happens once per deterministic key."""

import hashlib
import json
import os
import threading
from pathlib import Path

LOCK = threading.Lock()


def idempotency_key(step: str, payload: dict) -> str:
    blob = step + json.dumps(payload, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:20]


class Ledger:
    """side_effects.json plus one output file per effect, named by the key.

    If the process dies after writing the file and before updating the ledger, the
    next run writes the same file name again, so nothing is duplicated.
    """

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.path = folder / "side_effects.json"

    def read(self) -> dict:
        return json.loads(self.path.read_text("utf-8")) if self.path.exists() else {}

    def _save(self, data: dict) -> None:
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, indent=2, sort_keys=True), "utf-8")
        os.replace(temporary, self.path)

    def _file(self, step: str, key: str) -> Path:
        return self.folder / "effects" / f"{step}_{key}.json"

    def once(self, step: str, payload: dict, content: dict, run_id: str) -> dict:
        key = idempotency_key(step, payload)
        with LOCK:
            data = self.read()
            if key in data:
                return {"skipped": True, "key": key}
            target = self._file(step, key)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(content, indent=2), "utf-8")
            data[key] = {"step": step, "run_id": run_id, **content}
            self._save(data)
        return {"skipped": False, "key": key}

    def undo(self, step: str, payload: dict, run_id: str) -> None:
        """Remove an effect, but only if this run created it."""
        key = idempotency_key(step, payload)
        with LOCK:
            data = self.read()
            if data.get(key, {}).get("run_id") == run_id:
                self._file(step, key).unlink(missing_ok=True)
                del data[key]
                self._save(data)
