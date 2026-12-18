"""Live check of the Brand Strategist: one real run, then validate it.

Costs a few rupees (Gemini text + Google Search grounding), billed to the card.

Usage (repo root, after `gcloud auth application-default login`):
    uv run python scripts/verify_strategist.py
    uv run python scripts/verify_strategist.py --brief "Launch campaign for ..."

Checks:
  1. Output has the four labelled sections, in order, with no copy/design drift.
  2. Google Search was actually used (grounding metadata present).
  3. Every search query the model ran contains the current year.
Saves the full response to verification/strategist-<timestamp>.md as evidence.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agents"))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from google.adk.runners import InMemoryRunner  # noqa: E402
from google.genai import types  # noqa: E402

from brand_strategist.agent import root_agent  # noqa: E402
from brand_strategist.output_contract import validate_strategist_output  # noqa: E402

DEFAULT_BRIEF = (
    "Launch campaign for EcoFlow, a smart water bottle that tracks hydration. "
    "Target health-conscious millennials."
)


async def run(brief: str) -> tuple[str, list[str], int]:
    runner = InMemoryRunner(agent=root_agent, app_name="verify_strategist")
    session = await runner.session_service.create_session(
        app_name="verify_strategist", user_id="verifier"
    )
    message = types.Content(role="user", parts=[types.Part(text=brief)])
    final_text, queries, sources = "", [], 0
    async for event in runner.run_async(
        user_id="verifier", session_id=session.id, new_message=message
    ):
        gm = getattr(event, "grounding_metadata", None)
        if gm:
            queries.extend(gm.web_search_queries or [])
            sources += len(gm.grounding_chunks or [])
        if event.is_final_response() and event.content and event.content.parts:
            final_text = "".join(p.text or "" for p in event.content.parts if not p.thought)
    return final_text, queries, sources


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--brief", default=DEFAULT_BRIEF)
    args = parser.parse_args()

    year = str(datetime.date.today().year)
    print(f"model={root_agent.model}\nbrief={args.brief}\n")
    t0 = time.perf_counter()
    text, queries, sources = asyncio.run(run(args.brief))
    elapsed = time.perf_counter() - t0

    print(text or "(empty response)")
    print("\n" + "-" * 70)
    contract = validate_strategist_output(text)
    queries_without_year = [q for q in queries if year not in q]
    checks = [
        ("four sections, in order, no drift", contract.ok, contract.summary()),
        ("google_search used", bool(queries), f"{len(queries)} queries, {sources} sources"),
        (f"every query contains {year}", bool(queries) and not queries_without_year,
         f"missing year: {queries_without_year}" if queries_without_year else "all queries dated"),
    ]
    for name, ok, detail in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")
    if queries:
        print("\nsearch queries:\n  " + "\n  ".join(queries))
    print(f"\n{elapsed:.1f}s")

    out_dir = ROOT / "verification"
    out_dir.mkdir(exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = out_dir / f"strategist-{stamp}.md"
    out.write_text(
        f"# Brand Strategist verification {stamp}\n\nModel: `{root_agent.model}`\n\n"
        f"Brief: {args.brief}\n\n## Checks\n\n"
        + "\n".join(f"- {'PASS' if ok else 'FAIL'} {n}: {d}" for n, ok, d in checks)
        + "\n\n## Search queries\n\n" + "\n".join(f"- {q}" for q in queries)
        + f"\n\n## Response\n\n{text}\n"
    )
    print(f"saved {out.relative_to(ROOT)}")
    return 0 if all(ok for _, ok, _ in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
