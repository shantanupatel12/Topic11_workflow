"""One agent loop shared by every domain. It contains no domain-specific logic."""

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable

Tools = dict[str, dict[str, Any]]
Messages = list[dict[str, str]]
Model = Callable[[Messages], tuple[str, int]]  # returns (reply text, tokens)


@dataclass
class Agent:
    tools: Tools
    system_prompt: str
    model: Model
    max_steps: int = 10
    fixes: bool = True  # generic fixes for the failure classes; False = baseline
    trace: list[dict[str, Any]] = field(default_factory=list)

    def _system(self) -> str:
        lines = []
        for name, tool in self.tools.items():
            line = f"- {name}({', '.join(tool['args'])}): {tool['desc']}"
            if self.fixes:
                example = {a: f"<{a}>" for a in tool["args"]}
                line += f" Example: {json.dumps({'action': name, 'args': example})}"
            lines.append(line)
        return (
            f"{self.system_prompt}\nTools:\n" + "\n".join(lines) + "\n"
            'Reply with ONLY one JSON object: {"thought": "", "action": '
            '"a tool name or final", "args": {}, "answer": ""}'
        )

    def _execute(self, action: str, args: Any) -> str:
        tool = self.tools.get(action)
        if tool is None:
            hint = f". Valid tools: {', '.join(self.tools)}" if self.fixes else ""
            return f"unknown tool {action}{hint}"
        required = set(tool["args"]) - set(tool.get("optional", []))
        if not isinstance(args, dict) or not required <= set(args) <= set(tool["args"]):
            return f"bad arguments: {action} needs {tool['args']}"
        try:
            return str(tool["fn"](**args))
        except Exception as exc:  # a tool error becomes an observation
            return f"error: {type(exc).__name__}"

    def run(self, goal: str) -> dict[str, Any]:
        self.trace = []
        messages = [
            {"role": "system", "content": self._system()},
            {"role": "user", "content": goal},
        ]
        started, tokens, last_call = time.time(), 0, None
        ok, answer = False, "step limit"
        for step in range(1, self.max_steps + 1):
            raw, used = self.model(messages)
            tokens += used
            entry: dict[str, Any] = {"step": step, "goal": goal}
            try:
                decision = json.loads(raw)
                action = str(decision["action"])
                args = decision.get("args") or {}
            except (ValueError, KeyError, TypeError, AttributeError):
                decision, action, args = {}, "invalid_reply", {}
            entry.update(thought=decision.get("thought", ""), action=action, args=args)
            used_tool = any(s.get("observation_source") == "environment" for s in self.trace)
            if action == "final" and (used_tool or not self.fixes):
                ok, answer = True, str(decision.get("answer", ""))
                self.trace.append(entry)
                break
            call = json.dumps([action, args], sort_keys=True)
            if action == "final":
                observation, source = "final refused: use a tool first", "runtime"
            elif action == "invalid_reply":
                observation, source = "reply was not valid JSON", "runtime"
            elif self.fixes and call == last_call:
                observation, source = "repeated call blocked: try something else", "runtime"
                last_call = None  # one deliberate retry is allowed afterwards
            else:
                observation, source = self._execute(action, args), "environment"
                last_call = call
            entry.update(observation=observation[:800], observation_source=source)
            self.trace.append(entry)
            reminder = f"\nGoal: {goal}" if self.fixes else ""
            messages += [
                {"role": "assistant", "content": raw},
                {"role": "user", "content": f"Observation: {observation[:800]}{reminder}"},
            ]
        return {
            "ok": ok,
            "answer": answer,
            "steps": len(self.trace),
            "secs": round(time.time() - started, 2),
            "tokens": tokens,
            "trace": self.trace,
        }
