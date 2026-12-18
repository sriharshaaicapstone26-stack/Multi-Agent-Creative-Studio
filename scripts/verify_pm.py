"""Live check of the Project Manager on a fixed, already-approved campaign.

Costs pennies (one agent's text calls). With NOTION_* set in .env it also exercises the
Notion MCP branch (needs Node.js; uses npx if notion-mcp-server is not installed).

Usage (repo root):
    uv run python scripts/verify_pm.py

Checks: five sections, dated timeline, >= 3 task rows, Notion Status filled in; reports
which Notion tools were called and whether any returned a recovery hint.
"""

from __future__ import annotations

import asyncio
import sys

from _live import envelope, report, run_agent, save_evidence

from project_manager.agent import notion_config, root_agent as pm
from project_manager.output_contract import validate_pm_output

BRIEF = ("Launch campaign for EcoFlow, a smart water bottle that tracks hydration. "
         "Target health-conscious millennials.")
CAPTIONS = """**Caption 1 (Inspirational): Your Best Streak Yet**
**Caption 2 (Educational): The 2pm Slump Is Thirst**
**Caption 3 (Community): The Refill Crew**"""
IMAGES = """- Visual 1: gs://example-bucket/campaign-images/caption1_streak.png
- Visual 2: gs://example-bucket/campaign-images/caption2_slump.png
- Visual 3: gs://example-bucket/campaign-images/caption3_crew.png"""
REVIEW = "**OVERALL ASSESSMENT:**\n- All Approved: YES\n- Priority Revisions: None\n- Overall Score: 8/10"


async def main_async() -> int:
    mode = "Notion MCP" if notion_config() else "text only (no NOTION_* in .env)"
    print(f"mode: {mode}\n")
    run = await run_agent(pm, envelope(brief=BRIEF, captions=CAPTIONS, images=IMAGES, critic_feedback=REVIEW))
    print(run.text or "(empty response)")
    print("-" * 70)
    contract = validate_pm_output(run.text)
    notion_calls = [n for n, _ in run.tool_calls if n.startswith("API-")]
    hints = [n for n, r in run.tool_results if "Recovery hint" in str(r)]
    checks = [("plan format", contract.ok, contract.summary())]
    if notion_config():
        checks.append(("Notion tools called", bool(notion_calls), f"{len(notion_calls)} calls: {sorted(set(notion_calls))}"))
        checks.append(("Notion errors turned into hints (info)", True, f"{len(hints)} hinted: {hints or 'none'}"))
    ok = report(checks)
    path = save_evidence("pm", f"Project Manager verification ({mode})", checks, {"Plan": run.text})
    print(f"saved {path.relative_to(path.parents[1])}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main_async()))
