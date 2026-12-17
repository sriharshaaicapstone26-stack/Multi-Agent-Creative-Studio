"""Offline checks for the Copywriter. No model or network calls."""

from __future__ import annotations

import pytest

from copywriter.output_contract import parse_captions, validate_copywriter_output

GOOD = """**Caption 1 (Inspirational): Your Best Streak Yet**
You track steps. Why not sips?
EcoFlow turns hydration into a streak you will not want to break.
.
#EcoFlow #HydrationHabit #SmartBottle #WellnessGoals #MillennialHealth
CTA: Save this and start your 7-day hydration streak tomorrow.

**Caption 2 (Educational): The 2pm Slump Is Thirst**
Most afternoon fatigue is mild dehydration, not a lack of coffee.
EcoFlow glows when you are falling behind, so you fix it before the slump.
.
#HydrationFacts #EcoFlow #EnergyBoost #HealthyHabits #WorkdayWellness #SmartBottle
CTA: Share this with the coworker who lives on cold brew.

**Caption 3 (Community): The Refill Crew**
We are the people who refill at every station.
Tag your hydration buddy and join this week's EcoFlow challenge.
.
#RefillCrew #EcoFlow #HydrationChallenge #WellnessCommunity #DrinkUp
CTA: Comment with the friend who needs this challenge most.
"""


def test_good_output_passes():
    r = validate_copywriter_output(GOOD)
    assert r.ok, r.summary()
    assert [c.tone for c in r.captions] == ["Inspirational", "Educational", "Community"]


def test_parse_extracts_parts():
    c = parse_captions(GOOD)[1]
    assert c.number == 2 and c.title == "The 2pm Slump Is Thirst"
    assert c.hook.startswith("Most afternoon fatigue")
    assert len(c.hashtags) == 6 and c.ctas == ["Share this with the coworker who lives on cold brew."]


def test_only_two_captions_fails():
    two = GOOD.split("**Caption 3")[0]
    assert "expected 3 captions, found 2" in validate_copywriter_output(two).summary()


def test_repeated_tone_fails():
    bad = GOOD.replace("(Community)", "(Educational)")
    assert "tones repeat" in validate_copywriter_output(bad).summary()


def test_too_few_hashtags_fails():
    bad = GOOD.replace("#RefillCrew #EcoFlow #HydrationChallenge #WellnessCommunity #DrinkUp", "#EcoFlow #DrinkUp")
    assert "caption 3: 2 hashtags" in validate_copywriter_output(bad).summary()


def test_missing_cta_fails():
    bad = GOOD.replace("CTA: Comment with the friend who needs this challenge most.", "")
    assert "caption 3: 0 CTA lines" in validate_copywriter_output(bad).summary()


@pytest.mark.parametrize("opener", ["Introducing EcoFlow!", "Are you ready to hydrate?"])
def test_generic_opener_fails(opener):
    bad = GOOD.replace("You track steps. Why not sips?", opener)
    assert "generic opener" in validate_copywriter_output(bad).summary()


def test_bold_cta_label_is_accepted():
    assert validate_copywriter_output(GOOD.replace("CTA:", "**CTA:**")).ok


# ---- skill + agent wiring ------------------------------------------------------

def test_skill_loads_with_reference_files():
    from copywriter.agent import instagram_skill

    assert instagram_skill.name == "instagram-copywriting"
    resources = instagram_skill.resources
    refs = set((resources.references or {}).keys())
    assets = set((resources.assets or {}).keys())
    assert {"caption-formulas.md", "platform-guide.md"} <= refs
    assert "brand-voice-examples.md" in assets


def test_agent_uses_skill_toolset_and_env_model():
    from google.adk.tools.skill_toolset import SkillToolset

    from copywriter.agent import root_agent

    assert root_agent.model == "test-model"
    assert any(isinstance(t, SkillToolset) for t in root_agent.tools)


def test_instruction_has_no_state_placeholders():
    # Plain-string ADK instructions treat {name} as session-state placeholders.
    from copywriter.agent import SYSTEM_INSTRUCTION

    assert "{" not in SYSTEM_INSTRUCTION and "}" not in SYSTEM_INSTRUCTION
    assert "EXACTLY 3 captions" in SYSTEM_INSTRUCTION
    assert "CRITIC_FEEDBACK" in SYSTEM_INSTRUCTION
