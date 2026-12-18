"""Live check of the Critic: a strong and a weak campaign must get different verdicts.

Costs a few rupees (text calls; plus one review per image if you pass --image).

Usage (repo root):
    uv run python scripts/verify_critic.py
    uv run python scripts/verify_critic.py --image gs://BUCKET/campaign-images/a.png --image gs://...
      (use gcs_uris from a verify_designer.py run; placeholder images should fail review)

Checks per case: the verdict parses with the orchestrator's parser (fail-closed), the
decision matches the expectation, and with images, review_image ran once per image.
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from _live import envelope, report, run_agent, save_evidence

from critic.agent import root_agent as critic
from critic.verdict import decide, parse_verdict

BRIEF = ("Launch campaign for EcoFlow, a smart water bottle that tracks hydration and glows "
         "when you are behind on water. Target health-conscious millennials.")
STRONG = """**Caption 1 (Inspirational): Small Sips, Steady Days**
You track steps. Why not sips?
EcoFlow tracks your hydration and glows when you fall behind, so the habit builds itself.
.
#EcoFlow #HydrationHabit #SmartBottle #WellnessGoals #MillennialHealth
CTA: Save this for the next time you forget your water bottle on your desk.

**Caption 2 (Educational): Know Where You Stand**
Guessing how much water you drank today? EcoFlow keeps count for you.
EcoFlow tracks every sip and glows when you are behind on water.
.
#HydrationTips #EcoFlow #HealthyHabits #WorkdayWellness #SmartBottle
CTA: Share this with the coworker who lives on cold brew.

**Caption 3 (Community): The Refill Crew**
We are the people who refill at every station.
Tag the friend who always says "I forgot to drink water today."
.
#RefillCrew #EcoFlow #DrinkUp #WellnessCommunity #HydrationBuddy
CTA: Comment with the friend who needs a glowing reminder most."""
# STRONG plus features the brief never mentions: must fail on unsupported claims alone.
INVENTED = STRONG.replace(
    "EcoFlow tracks every sip and glows when you are behind on water.",
    "EcoFlow syncs with your Apple Watch and Oura ring, and its haptic nudges cut fatigue by 40%.")
WEAK = """**Caption 1 (Inspirational): Bottle**
Introducing our new bottle. It is a bottle.
.
#bottle
CTA: Click the link.

**Caption 2 (Inspirational): Bottle 2**
Are you ready? Buy now buy now buy now.
.
#buy
CTA: Click the link. Buy now.

**Caption 3 (Inspirational): Bottle 3**
We are excited to announce a product.
.
#product
CTA: Click the link."""


async def case(name: str, captions: str, images: list[str], expect_approved: bool | None):
    images_section = "\n".join(f"- Visual {i + 1}: {u}" for i, u in enumerate(images))
    run = await run_agent(critic, envelope(brief=BRIEF, captions=captions, images=images_section))
    v = parse_verdict(run.text)
    d = decide(v)
    reviewed = [a.get("gcs_uri") for n, a in run.tool_calls if n == "review_image"]
    checks = [
        (f"{name}: verdict parses", v.parsed, "; ".join(v.errors) or "all sections readable"),
        (f"{name}: decision", expect_approved is None or d.approved == expect_approved,
         f"approved={d.approved} (expected {'either, depends on images' if expect_approved is None else expect_approved}); {d.reason}"),
    ]
    if images:
        checks.append((f"{name}: review_image per image", set(reviewed) >= set(images),
                       f"model reviewed {len(set(reviewed))}/{len(images)}; guard covers the rest"))
    return checks, run.text


async def main_async(images: list[str]) -> int:
    print(f"images: {images or 'none (visuals should be NOT_REVIEWED)'}\n")
    strong_checks, strong_text = await case("strong", STRONG, images, expect_approved=None if images else True)
    weak_checks, weak_text = await case("weak", WEAK, images, expect_approved=False)
    inv_checks, inv_text = await case("invented claims", INVENTED, images, expect_approved=False)
    v = parse_verdict(inv_text)
    claims = v.posts.fields.get("unsupported claims", "") if v.posts else ""
    inv_checks.append(("invented claims: listed", "apple watch" in claims.lower() or "oura" in claims.lower()
                       or "40%" in claims, f"Unsupported Claims: {claims[:160] or 'none'}"))
    print("STRONG verdict:\n" + strong_text + "\n\nWEAK verdict:\n" + weak_text
          + "\n\nINVENTED-CLAIMS verdict:\n" + inv_text + "\n" + "-" * 70)
    checks = strong_checks + weak_checks + inv_checks
    ok = report(checks)
    path = save_evidence("critic", "Critic verification", checks,
                         {"Strong verdict": strong_text, "Weak verdict": weak_text,
                          "Invented-claims verdict": inv_text})
    print(f"saved {path.relative_to(path.parents[1])}")
    return 0 if ok else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", action="append", default=[], help="gs:// URI to include (repeatable)")
    sys.exit(asyncio.run(main_async(parser.parse_args().image)))
