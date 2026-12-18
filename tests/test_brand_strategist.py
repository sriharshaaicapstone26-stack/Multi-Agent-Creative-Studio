"""Offline checks for the Brand Strategist. No model or network calls."""

from __future__ import annotations

import datetime
import os
import subprocess
import sys
from pathlib import Path

import pytest

from brand_strategist.output_contract import SECTIONS, validate_strategist_output

ROOT = Path(__file__).resolve().parents[1]

GOOD = """Assumption: EcoFlow is a new entrant; pricing unknown.

**Audience Insights:**
- Millennials track sleep and steps; hydration is the next habit they want to quantify [source].
- They discover products through Reels and creator reviews.

**Competitive Analysis:**
- HidrateSpark: glowing-bottle reminders; gap: little community content.
- LARQ: premium self-cleaning angle; gap: no habit coaching.

**Trending Topics:**
- #WaterTok style hydration challenges are trending in 2026.
- "Habit stacking" content.
- Sustainability and refill culture.

**Key Strategic Insights:**
- Position hydration as a trackable streak, like steps.
- Community challenges are an open lane.
"""


def test_good_output_passes():
    result = validate_strategist_output(GOOD)
    assert result.ok, result.summary()


def test_trending_hashtags_are_not_scope_drift():
    assert "#WaterTok" in GOOD
    assert validate_strategist_output(GOOD).drift == []


@pytest.mark.parametrize("section", SECTIONS)
def test_missing_section_fails(section):
    text = GOOD.replace(f"**{section}:**", "**Something Else:**")
    result = validate_strategist_output(text)
    assert not result.ok
    assert section in result.missing_sections


def test_markdown_heading_style_is_accepted():
    text = GOOD
    for s in SECTIONS:
        text = text.replace(f"**{s}:**", f"## {s}")
    assert validate_strategist_output(text).ok


def test_out_of_order_fails():
    a, b = "**Audience Insights:**", "**Trending Topics:**"
    text = GOOD.replace(a, "@@A@@").replace(b, a).replace("@@A@@", b)
    assert validate_strategist_output(text).out_of_order


@pytest.mark.parametrize(
    "extra",
    [
        "\nCaption 1: Stay hydrated, stay winning!\n",
        "\n**Captions:**\n- Sip happens.\n",
        "\nImage prompt: a glowing bottle on a desk.\n",
    ],
)
def test_copy_or_design_drift_fails(extra):
    result = validate_strategist_output(GOOD + extra)
    assert not result.ok and result.drift, result.summary()


# ---- agent wiring -------------------------------------------------------------

def _import_agent(env_overrides: dict[str, str]) -> subprocess.CompletedProcess:
    """Import the agent in a fresh interpreter so module-level config is re-read."""
    env = {**os.environ, **env_overrides}
    code = (
        "import sys; sys.path.insert(0, 'agents');"
        "from brand_strategist import agent as a;"
        "print(a.root_agent.name, a.root_agent.model,"
        " [getattr(t, 'name', type(t).__name__) for t in a.root_agent.tools],"
        " a.root_agent.before_model_callback.__name__)"
    )
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=120)


def test_agent_wiring_uses_env_model_and_google_search():
    p = _import_agent({"GEMINI_MODEL": "model-from-env"})
    assert p.returncode == 0, p.stderr[-2000:]
    out = p.stdout.strip().splitlines()[-1]
    assert out.startswith("brand_strategist model-from-env")
    assert "google_search" in out
    assert out.endswith("add_date_context")  # today's date is appended per request


def test_missing_model_fails_fast():
    # An empty value already in the environment wins over .env (load_dotenv does not override).
    p = _import_agent({"GEMINI_MODEL": ""})
    assert p.returncode != 0
    assert "GEMINI_MODEL is not set" in p.stderr


# ---- instruction ------------------------------------------------------------------

@pytest.fixture
def instruction(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "test-model")
    from brand_strategist.agent import build_instruction
    return build_instruction(None)


def test_instruction_uses_current_year(instruction):
    year = datetime.date.today().year
    assert f"The current year is {year}." in instruction
    assert f'Include "{year}" in every search query' in instruction


def test_instruction_has_no_unfilled_placeholders(instruction):
    assert "{" not in instruction and "}" not in instruction


def test_instruction_names_all_sections_and_forbids_copy(instruction):
    for s in SECTIONS:
        assert f"**{s}:**" in instruction
    assert "DO NOT write captions" in instruction
    assert "DO NOT write image prompts" in instruction


def test_year_is_computed_per_call(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "test-model")
    from brand_strategist import agent

    class FakeDate(datetime.date):
        @classmethod
        def today(cls):
            return cls(2031, 1, 2)

    monkeypatch.setattr(agent.datetime, "date", FakeDate)
    assert "The current year is 2031." in agent.build_instruction(None)
