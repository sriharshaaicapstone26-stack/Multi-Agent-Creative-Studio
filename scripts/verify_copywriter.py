"""Live check of the Copywriter, fed by a real Brand Strategist run.

Costs a few rupees (two agents' text calls + one round of Google Search).

Usage (repo root):
    uv run python scripts/verify_copywriter.py
    uv run python scripts/verify_copywriter.py --brief "Launch campaign for ..."

Checks:
  1. Exactly 3 captions, distinct tones, 5-10 hashtags and one CTA each, no generic opener.
  2. The skill was actually used: load_skill was called, and at least one reference
     file was loaded with load_skill_resource.
Saves the research, the prompt sent and the captions to verification/copywriter-*.md.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time

from _live import envelope, report, run_agent, save_evidence

from brand_strategist.agent import root_agent as strategist
from copywriter.agent import root_agent as copywriter
from copywriter.output_contract import validate_copywriter_output

DEFAULT_BRIEF = (
    "Launch campaign for EcoFlow, a smart water bottle that tracks hydration. "
    "Target health-conscious millennials."
)


async def main_async(brief: str) -> int:
    t0 = time.perf_counter()
    print("1/2 Brand Strategist...")
    research = await run_agent(strategist, brief)
    prompt = envelope(brief=brief, research=research.text)
    print("2/2 Copywriter...")
    copy = await run_agent(copywriter, prompt)
    print("\n" + (copy.text or "(empty response)") + "\n" + "-" * 70)

    contract = validate_copywriter_output(copy.text)
    names = [n for n, _ in copy.tool_calls]
    resources = [a.get("file_path") or str(a) for n, a in copy.tool_calls
                 if n == "load_skill_resource"]
    checks = [
        ("caption format", contract.ok, contract.summary()),
        ("skill loaded", "load_skill" in names, f"tool calls: {names or 'none'}"),
        ("skill reference used", bool(resources), f"resources: {resources or 'none'}"),
        ("strategist produced research", bool(research.text.strip()), f"{len(research.text)} chars"),
    ]
    ok = report(checks)
    print(f"\n{time.perf_counter() - t0:.1f}s")
    path = save_evidence("copywriter", "Copywriter verification", checks, {
        "Brief": brief, "Research (Strategist)": research.text,
        "Prompt sent to Copywriter": prompt, "Captions": copy.text,
    })
    print(f"saved {path.relative_to(path.parents[1])}")
    return 0 if ok else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--brief", default=DEFAULT_BRIEF)
    sys.exit(asyncio.run(main_async(parser.parse_args().brief)))
