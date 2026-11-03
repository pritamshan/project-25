"""A stand-in for OpenRouter: deterministic replies behind an httpx transport.

It reads only the prompt, as a model would, so the real client, parsers and budget run unchanged.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re

import httpx

from .config import RUBRIC
from .engine import decide
from .schemas import REVISION_MARKER, Verdict

_PHASES = {
    "ARENA SPAWN": "spawn",
    "ARENA ATTACK": "attack",
    "ARENA DEFENCE": "defence",
    "ARENA JUDGEMENT": "judge",
    "ARENA CHAMPIONSHIP JUDGEMENT": "judge",
}


class MockOpenRouter:
    """Answers chat completion requests from fixtures.

    Args:
        faults: {(phase, nth call of that phase): fault}, where a fault is "500", "401",
            "429", "429-daily", "timeout", "invalid" or "truncated"
        delay: seconds to wait before answering
        free_left: what the key check reports as today's remaining free-model requests
    """

    def __init__(self, faults: dict[tuple[str, int], str] | None = None, delay: float = 0.0,
                 free_left: int = 1000):
        self.faults = faults or {}
        self.delay = delay
        self.free_left = free_left
        self.calls: list[tuple[str, str]] = []  # (phase, prompt) of model requests
        self.headers: list[httpx.Headers] = []  # of every request, key checks included
        self.formats: list[tuple[str, dict | None]] = []  # (phase, response_format) of model requests
        self.transport = httpx.MockTransport(self.handle)

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.headers.append(request.headers)
        if request.method == "GET":  # GET /api/v1/key
            return httpx.Response(200, json={"data": {"free_model_daily_requests": {
                "used": 1000 - self.free_left, "limit": 1000, "remaining": self.free_left,
            }}})
        payload = json.loads(request.content)
        prompt = payload["messages"][0]["content"]
        phase = _PHASES[prompt.split("\n", 1)[0]]
        self.calls.append((phase, prompt))
        self.formats.append((phase, payload.get("response_format")))
        fault = self.faults.get((phase, sum(p == phase for p, _ in self.calls)))
        await asyncio.sleep(self.delay)

        if fault == "timeout":
            raise httpx.ReadTimeout("mock timeout", request=request)
        if fault == "429":
            return httpx.Response(429, headers={"retry-after": "0"}, text="Rate limit exceeded")
        if fault == "429-daily":
            return httpx.Response(429, text="Rate limit exceeded: free-models-per-day")
        if fault in ("401", "500"):
            return httpx.Response(int(fault), text="mock error")

        content = "I cannot answer that." if fault == "invalid" else self.reply(phase, prompt)
        return httpx.Response(200, json={
            "choices": [{
                "message": {"content": content},
                "finish_reason": "length" if fault == "truncated" else "stop",
            }],
            "usage": {"prompt_tokens": len(prompt) // 4, "completion_tokens": len(content) // 4,
                      "cost": 0},
        })

    def reply(self, phase: str, prompt: str) -> str:
        """The content of a successful reply. The same prompt always gets the same one."""
        digest = hashlib.sha256(prompt.encode()).digest()
        tag = digest.hex()[:6]
        if phase == "spawn":
            return _solution(f"Mock solution {tag}", prompt, "A second concrete step.")
        if phase == "attack":
            attacks = [
                {"category": "MISSING", "severity": "MAJOR", "where": "step 2",
                 "problem": f"Mock attack {tag}: step 2 has no way to check its result."},
                {"category": "BREAKS", "severity": "MINOR", "where": "step 1",
                 "problem": f"Mock attack {tag}: step 1 assumes the input exists."},
                {"category": "VAGUE", "severity": "MINOR", "where": "the last line",
                 "problem": f"Mock attack {tag}: no owner is named."},
            ]
            return json.dumps({"attacks": attacks[: 1 + digest[0] % 3]})
        if phase == "defence":
            responses = [
                {"id": n, "decision": "CONCEDE" if n % 2 else "REBUT",
                 "reason": f"Mock reason {tag} for attack {n}."}
                for n in _attack_ids(prompt)
            ]
            revised = _solution(f"Revised mock solution {tag}", prompt,
                                "A second concrete step, with a check of its result.")
            return f"{json.dumps({'responses': responses})}\n{REVISION_MARKER}\n{revised}"
        return json.dumps(_verdict(prompt, digest))


def _solution(title: str, prompt: str, second_step: str) -> str:
    task = prompt.partition("(identical for every competitor) ===\n")[2].split("\n", 1)[0]
    return (f"## {title}\n\nFor the task: {task[:100]}\n\n1. A first concrete step.\n"
            f"2. {second_step}\n\n**Note:** fixture text. No model wrote this.")


def _attack_ids(text: str) -> list[int]:
    return [int(n) for n in re.findall(r"^ATTACK (\d+) \[", text, re.MULTILINE)]


def _verdict(prompt: str, digest: bytes) -> dict:
    sections = {
        label: prompt.split(f"=== CANDIDATE {label} ===")[1]
        .split(f"=== END OF CANDIDATE {label} ===")[0]
        for label in ("A", "B")
    }
    candidates = {}
    for offset, (label, section) in enumerate(sections.items()):
        candidates[label] = {
            "scores": {name: 6 + digest[offset * 5 + i] % 4 for i, name in enumerate(RUBRIC)},
            "fatal_flaw": None,
            "attack_checks": [
                {"id": n, "verdict": ("FIXED", "REBUTTED", "STANDING")[digest[10 + offset + n] % 3],
                 "note": "Mock check."}
                for n in _attack_ids(section)
            ],
        }
    verdict = {"candidates": candidates, "preferred": "AB"[digest[0] % 2],
               "reason": f"Mock verdict {digest.hex()[:6]}."}

    if prompt.startswith("ARENA CHAMPIONSHIP"):
        winner = decide(Verdict.model_validate(verdict))[0]
        revised = sections[winner].split("-- revised solution --")[1]
        revised = revised.split("-- attacks it received --")[0].strip()
        verdict["final_response"] = {"based_on": winner, "text": f"{revised}\n\n(Mock polish.)"}
    return verdict
