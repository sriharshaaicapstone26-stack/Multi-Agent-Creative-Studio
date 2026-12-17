"""Live check of the Designer: one run on fixed sample captions.

Cost depends on DESIGNER_IMAGE_MODE in .env:
  placeholder  text calls only (pennies); images are free local PNGs
  cached/real  plus up to 3 Gemini images (a few rupees each)
Requires the GCS_IMAGES_BUCKET bucket to exist.

Usage (repo root):
    uv run python scripts/verify_designer.py
    DESIGNER_IMAGE_MODE=real uv run python scripts/verify_designer.py

Checks:
  1. generate_image succeeded once per caption (tool results, not the reply text).
  2. Each returned gcs_uri exists in the bucket (the Critic will read from there).
  3. Each image's pixel size matches its requested aspect ratio.
  4. The agent's reply quotes every gcs_uri exactly as the tool returned it.
"""

from __future__ import annotations

import asyncio
import os
import sys
import time

from _live import envelope, report, run_agent, save_evidence

from designer.agent import root_agent as designer
from designer.image_gen_tool import ASPECTS, _bucket, image_size

BRIEF = ("Launch campaign for EcoFlow, a smart water bottle that tracks hydration. "
         "Target health-conscious millennials.")
CAPTIONS = """**Caption 1 (Inspirational): Your Best Streak Yet**
You track steps. Why not sips?
.
#EcoFlow #HydrationHabit #SmartBottle #WellnessGoals #MillennialHealth
CTA: Save this and start your 7-day hydration streak tomorrow.

**Caption 2 (Educational): The 2pm Slump Is Thirst**
Most afternoon fatigue is mild dehydration, not a lack of coffee.
.
#HydrationFacts #EcoFlow #EnergyBoost #HealthyHabits #WorkdayWellness
CTA: Share this with the coworker who lives on cold brew.

**Caption 3 (Community): The Refill Crew**
We are the people who refill at every station.
.
#RefillCrew #EcoFlow #HydrationChallenge #WellnessCommunity #DrinkUp
CTA: Comment with the friend who needs this challenge most."""


async def main_async() -> int:
    mode = os.environ.get("DESIGNER_IMAGE_MODE", "real")
    bucket_name = os.environ.get("GCS_IMAGES_BUCKET", "")
    print(f"mode={mode} bucket={bucket_name}\n")
    t0 = time.perf_counter()
    run = await run_agent(designer, envelope(brief=BRIEF, captions=CAPTIONS))
    print(run.text or "(empty response)")
    print("-" * 70)

    calls = [a for n, a in run.tool_calls if n == "generate_image"]
    results = [r for n, r in run.tool_results if n == "generate_image"]
    succeeded = [r for r in results if r.get("status") == "success"]
    bucket = _bucket(bucket_name) if bucket_name else None
    existing, sizes_ok, details = [], [], []
    for r in succeeded:
        uri = r["gcs_uri"]
        blob = bucket.blob(uri.split(f"gs://{bucket_name}/", 1)[-1]) if bucket else None
        exists = bool(blob and blob.exists())
        existing.append(exists)
        if exists:
            size = image_size(blob.download_as_bytes())
            want = ASPECTS.get(r.get("aspect_ratio", ""), (None, None))[:2]
            # Gemini may return its own resolution; the ratio is what matters.
            ok = bool(size and want[0] and abs(size[0] / size[1] - want[0] / want[1]) < 0.03)
            sizes_ok.append(ok)
            details.append(f"{uri.rsplit('/', 1)[-1]}: {r.get('aspect_ratio')} -> {size}")
    not_quoted = [r["gcs_uri"] for r in succeeded if r["gcs_uri"] not in run.text]
    errors = [r.get("error") for r in results if r.get("status") != "success"]
    checks = [
        ("one successful image per caption", len(succeeded) >= 3,
         f"{len(succeeded)}/{len(calls)} calls succeeded" + (f"; errors: {errors}" if errors else "")),
        ("images exist in bucket", bool(existing) and all(existing), f"{sum(existing)}/{len(existing)}"),
        ("aspect ratio matches request", bool(sizes_ok) and all(sizes_ok), "; ".join(details) or "none"),
        ("reply quotes every gcs_uri exactly", bool(succeeded) and not not_quoted,
         f"missing: {not_quoted}" if not_quoted else "all quoted"),
    ]
    ok = report(checks)
    print(f"\n{time.perf_counter() - t0:.1f}s")
    path = save_evidence("designer", f"Designer verification (mode={mode})", checks,
                         {"Tool calls": "\n".join(f"- {c}" for c in calls), "Response": run.text})
    print(f"saved {path.relative_to(path.parents[1])}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main_async()))
