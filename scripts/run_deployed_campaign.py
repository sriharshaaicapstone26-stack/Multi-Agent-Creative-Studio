"""Run one full campaign through the deployed Creative Director (Agent Engine -> Cloud Run).

Prerequisite: deploy/deploy_orchestrator.py wrote AGENT_ENGINE_RESOURCE_NAME to .env.
Then:  uv run python scripts/run_deployed_campaign.py [--brief "..."]

Same output as run_local_campaign.py (calls, BLOCKED gates, orchestrator decisions, status,
revision history, orchestration log) and saves verification/deployed-campaign-<stamp>.md.
Costs what the deployed Designer's DESIGNER_IMAGE_MODE implies (placeholder = text calls only).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
import time

from _live import ROOT, save_evidence  # also loads .env

import vertexai
from vertexai import agent_engines

DEFAULT_BRIEF = ("Launch campaign for EcoFlow, a smart water bottle that tracks hydration. "
                 "Target health-conscious millennials.")
USER = "capstone-demo"


def _parts(event: dict) -> list[dict]:
    return (event.get("content") or {}).get("parts") or []


async def main_async(brief: str) -> int:
    resource = os.getenv("AGENT_ENGINE_RESOURCE_NAME", "").strip()
    if not resource:
        print("AGENT_ENGINE_RESOURCE_NAME is not set in .env. Deploy the orchestrator first.")
        return 2
    vertexai.init(project=os.getenv("GOOGLE_CLOUD_PROJECT"),
                  location=os.getenv("CLOUD_RUN_REGION", "us-central1"))
    remote = agent_engines.get(resource)
    session = await remote.async_create_session(user_id=USER)
    print(f"engine: {resource}\nsession: {session['id']}\nbrief: {brief}\n")

    t0, final, transcript = time.perf_counter(), "", []
    async for event in remote.async_stream_query(user_id=USER, session_id=session["id"], message=brief):
        for part in _parts(event):
            if part.get("function_call"):
                line = f"[{time.perf_counter() - t0:5.0f}s] -> {part['function_call'].get('name')}"
                print(line, flush=True); transcript.append(line)
            if part.get("function_response"):
                resp = part["function_response"]
                body = resp.get("response") or {}
                text = str(body.get("result", body)) if isinstance(body, dict) else str(body)
                if text.startswith("BLOCKED:"):
                    line = f"          BLOCKED {resp.get('name')}: {text[8:].strip()[:160]}"
                    print(line, flush=True); transcript.append(line)
                m = re.search(r"ORCHESTRATOR DECISION: (.*)", text)
                if m:
                    line = f"          DECISION: {m.group(1)[:200]}"
                    print(line, flush=True); transcript.append(line)
                if resp.get("name") == "get_image_links" and isinstance(body, dict):
                    signed = body.get("signed")
                    line = f"          image links: status={body.get('status')} signed={signed}"
                    print(line, flush=True); transcript.append(line)
        texts = [p["text"] for p in _parts(event) if p.get("text") and not p.get("thought")]
        if texts and event.get("author") == "creative_director":
            final = "".join(texts)  # the last text event from the director is the final answer

    stored = await remote.async_get_session(user_id=USER, session_id=session["id"])
    c = (stored.get("state") or {}).get("campaign", {})
    print("\n" + "=" * 70)
    status = next((ln for ln in final.splitlines() if ln.strip()), "(no final answer)")
    history = re.search(r"\*\*Revision history:\*\*(.*?)(?:\n\*\*|\Z)", final, re.S | re.I)
    print(f"STATUS LINE: {status}")
    print(f"APPROVED (code): {c.get('approved')}   failed reviews: {int(c.get('failed_reviews') or 0)}   "
          f"images: {len(c.get('images', []))}   planned: {bool(c.get('plan'))}")
    print("REVISION HISTORY:" + (history.group(1).rstrip() if history else " (section missing)"))
    print("ORCHESTRATION LOG:\n  " + "\n  ".join(c.get("log", [])))
    print(f"\n{time.perf_counter() - t0:.0f}s")
    checks = [
        ("pipeline reached the critic", any("critic" in x for x in c.get("log", [])), ""),
        ("plan only if approved", bool(c.get("plan")) == bool(c.get("approved")), ""),
    ]
    path = save_evidence("deployed-campaign", f"Full campaign on Agent Engine ({resource})", checks, {
        "Calls and decisions": "\n".join(transcript), "Orchestration log": "\n".join(c.get("log", [])),
        "Final answer": final})
    print(f"saved {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--brief", default=DEFAULT_BRIEF)
    sys.exit(asyncio.run(main_async(parser.parse_args().brief)))
