"""Model for the single agent step."""

import json
import os
import re
import time

import requests

URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
MODEL = os.environ.get("MODEL", "gemini-3.8-flash")


def gemini(messages: list[dict]) -> tuple[str, int]:
    body = {"model": MODEL, "temperature": 0, "messages": messages,
            "response_format": {"type": "json_object"}}
    headers = {"Authorization": f"Bearer {os.environ['GEMINI_API_KEY']}"}
    problem = ""
    for attempt in range(4):
        reply = requests.post(URL, json=body, headers=headers, timeout=60)
        if reply.status_code == 200:
            data = reply.json()
            return data["choices"][0]["message"]["content"], data["usage"]["total_tokens"]
        problem = f"HTTP {reply.status_code}"
        time.sleep(10 * (attempt + 1))
    raise RuntimeError(problem)


def rule_stand_in(messages: list[dict]) -> tuple[str, int]:
    """Offline substitute built from regular expressions. It is NOT an AI agent."""
    text = messages[1]["content"]
    total = re.search(r"total\s*:?\s*(?:rs\.?\s*)?([\d,]+)", text, re.I)
    answer = {"label": "invoice" if total else "other",
              "total": float(total.group(1).replace(",", "")) if total else 0}
    return json.dumps({"action": "final", "args": {}, "answer": json.dumps(answer)}), 0
