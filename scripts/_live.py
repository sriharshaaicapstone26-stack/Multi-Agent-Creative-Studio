"""Shared helpers for the live verify_*.py scripts (real model calls, cost money)."""

from __future__ import annotations

import datetime
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agents"))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from google.adk.runners import InMemoryRunner  # noqa: E402
from google.genai import types  # noqa: E402


@dataclass
class RunResult:
    text: str = ""
    tool_calls: list[tuple[str, dict]] = field(default_factory=list)
    tool_results: list[tuple[str, dict]] = field(default_factory=list)
    search_queries: list[str] = field(default_factory=list)
    sources: int = 0


async def run_agent(agent, message: str) -> RunResult:
    """Run one agent in-process on one message and collect its final text and tool calls."""
    runner = InMemoryRunner(agent=agent, app_name=f"verify_{agent.name}")
    session = await runner.session_service.create_session(
        app_name=f"verify_{agent.name}", user_id="verifier"
    )
    out = RunResult()
    content = types.Content(role="user", parts=[types.Part(text=message)])
    async for event in runner.run_async(user_id="verifier", session_id=session.id, new_message=content):
        for call in event.get_function_calls() or []:
            out.tool_calls.append((call.name, dict(call.args or {})))
        for resp in event.get_function_responses() or []:
            out.tool_results.append((resp.name, dict(resp.response or {})))
        gm = getattr(event, "grounding_metadata", None)
        if gm:
            out.search_queries.extend(gm.web_search_queries or [])
            out.sources += len(gm.grounding_chunks or [])
        if event.is_final_response() and event.content and event.content.parts:
            out.text = "".join(p.text or "" for p in event.content.parts if not p.thought)
    return out


def envelope(**sections: str) -> str:
    """Context envelope the Creative Director will send: labelled sections, in order."""
    return "\n\n".join(f"{name.upper()}:\n{body.strip()}" for name, body in sections.items() if body)


def report(checks: list[tuple[str, bool, str]]) -> bool:
    for name, ok, detail in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")
    return all(ok for _, ok, _ in checks)


def save_evidence(kind: str, title: str, checks, sections: dict[str, str]) -> Path:
    out_dir = ROOT / "verification"
    out_dir.mkdir(exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = out_dir / f"{kind}-{stamp}.md"
    body = [f"# {title} {stamp}", "", "## Checks", ""]
    body += [f"- {'PASS' if ok else 'FAIL'} {n}: {d}" for n, ok, d in checks]
    for heading, text in sections.items():
        body += ["", f"## {heading}", "", text]
    path.write_text("\n".join(body) + "\n")
    return path
