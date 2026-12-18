"""Each specialist must be able to publish an A2A agent card.

This is what `to_a2a(...)` does at server start-up (locally and on Cloud Run). It caught a
real bug: an instruction given as a function made the card builder crash at start-up,
which unit tests of the agents alone did not show. Building a card makes no model call.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPECIALISTS = ["brand_strategist", "copywriter", "designer", "critic", "project_manager"]


@pytest.mark.parametrize("name", SPECIALISTS)
def test_agent_card_builds(name):
    # Fresh interpreter, real model name (the card builder resolves it; no API call).
    code = (
        "import asyncio, sys; sys.path.insert(0, 'agents');"
        f"from {name}.agent import root_agent;"
        "from google.adk.a2a.utils.agent_card_builder import AgentCardBuilder;"
        "card = asyncio.run(AgentCardBuilder(agent=root_agent, rpc_url='http://localhost:9/').build());"
        "print(card.name, len(card.description) > 40)"
    )
    env = {**os.environ, "GEMINI_MODEL": "gemini-3-flash-preview", "NOTION_TOKEN": ""}
    p = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True,
                       text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-1500:]
    assert p.stdout.strip().splitlines()[-1] == f"{name} True"
