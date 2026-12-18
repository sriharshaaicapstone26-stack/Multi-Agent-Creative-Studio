"""Run one full campaign through the Creative Director over A2A, from the terminal.

Prerequisite (another terminal): `bash scripts/local_stack.sh start`
Then:  source .local-stack.env && uv run python scripts/run_local_campaign.py

Prints each specialist call as it happens (and any BLOCKED gate), the orchestrator's
decisions after each review, the final answer's status and revision history, and saves the
full transcript to verification/campaign-<timestamp>.md. Costs a few rupees in text calls;
images follow DESIGNER_IMAGE_MODE in .env (placeholder = free).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
import time

from _live import ROOT, save_evidence  # also loads .env and puts agents/ on sys.path

from google.adk.runners import InMemoryRunner
from google.genai import types

DEFAULT_BRIEF = ("Launch campaign for EcoFlow, a smart water bottle that tracks hydration. "
                 "Target health-conscious millennials.")
URL_VARS = ("STRATEGIST_AGENT_URL", "COPYWRITER_AGENT_URL", "DESIGNER_AGENT_URL", "CRITIC_AGENT_URL", "PM_AGENT_URL")


async def main_async(brief: str) -> int:
    missing = [v for v in URL_VARS if not os.getenv(v)]
    if missing:
        print(f"Missing {', '.join(missing)}. Run: source .local-stack.env")
        return 2
    from creative_director.agent import root_app
    from creative_director.orchestration import STATE_KEY

    runner = InMemoryRunner(app=root_app)
    session = await runner.session_service.create_session(app_name=runner.app_name, user_id="local")
    print(f"brief: {brief}\nimage mode: {os.getenv('DESIGNER_IMAGE_MODE', 'real')}\n")
    t0, final, transcript = time.perf_counter(), "", []
    async for ev in runner.run_async(user_id="local", session_id=session.id, new_message=types.Content(
            role="user", parts=[types.Part(text=brief)])):
        for call in ev.get_function_calls() or []:
            line = f"[{time.perf_counter() - t0:5.0f}s] -> {call.name}"
            print(line, flush=True); transcript.append(line)
        for resp in ev.get_function_responses() or []:
            text = str((resp.response or {}).get("result", resp.response))
            if text.startswith("BLOCKED:"):
                line = f"          BLOCKED {resp.name}: {text[8:].strip()[:160]}"
                print(line, flush=True); transcript.append(line)
            m = re.search(r"ORCHESTRATOR DECISION: (.*)", text)
            if m:
                line = f"          DECISION: {m.group(1)[:200]}"
                print(line, flush=True); transcript.append(line)
        if ev.is_final_response() and ev.content and ev.content.parts and ev.author == "creative_director":
            final = "".join(p.text or "" for p in ev.content.parts if not p.thought)

    state = (await runner.session_service.get_session(
        app_name=runner.app_name, user_id="local", session_id=session.id)).state
    c = state.get(STATE_KEY, {})
    print("\n" + "=" * 70)
    status = next((ln for ln in final.splitlines() if ln.strip()), "(no final answer)")
    history = re.search(r"\*\*Revision history:\*\*(.*?)(?:\n\*\*|\Z)", final, re.S | re.I)
    print(f"STATUS LINE: {status}")
    print(f"APPROVED (code): {c.get('approved')}   failed reviews: {c.get('failed_reviews')}   "
          f"images: {len(c.get('images', []))}   planned: {bool(c.get('plan'))}")
    print("REVISION HISTORY:" + (history.group(1).rstrip() if history else " (section missing)"))
    print("ORCHESTRATION LOG:\n  " + "\n  ".join(c.get("log", [])))
    print(f"\n{time.perf_counter() - t0:.0f}s")
    checks = [
        ("pipeline reached the critic", any("critic" in x for x in c.get("log", [])), ""),
        ("plan only if approved", bool(c.get("plan")) == bool(c.get("approved")), ""),
    ]
    path = save_evidence("campaign", "Full campaign over A2A", checks, {
        "Calls and decisions": "\n".join(transcript), "Orchestration log": "\n".join(c.get("log", [])),
        "Final answer": final})
    print(f"saved {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--brief", default=DEFAULT_BRIEF)
    sys.exit(asyncio.run(main_async(parser.parse_args().brief)))
