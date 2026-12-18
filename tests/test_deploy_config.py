"""Deployed images must run the versions the local tests ran (root uv.lock)."""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPECIALISTS = ("brand_strategist", "copywriter", "designer", "critic", "project_manager")


def _root_versions() -> dict[str, str]:
    lock = tomllib.loads((ROOT / "uv.lock").read_text())
    return {p["name"]: p["version"] for p in lock["package"] if "version" in p}


def _pins(text: str) -> dict[str, str]:
    pins = {}
    for line in text.splitlines():
        m = re.match(r'\s*"?([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?==([^",;\s]+)', line)
        if m:
            pins[m.group(1).lower().replace("_", "-")] = m.group(2)
    return pins


def test_specialist_locks_match_root_lock():
    root = _root_versions()
    for agent in SPECIALISTS:
        pins = _pins((ROOT / "agents" / agent / "requirements.lock").read_text())
        assert pins["google-adk"] == "1.31.1", agent
        mismatched = {n: (v, root.get(n)) for n, v in pins.items() if root.get(n) != v}
        assert not mismatched, f"{agent}: run scripts/lock_agents.sh ({mismatched})"


def test_dockerfiles_install_the_lock_and_skip_env_files():
    for agent in SPECIALISTS:
        folder = ROOT / "agents" / agent
        dockerfile = (folder / "Dockerfile").read_text()
        assert "-r requirements.lock" in dockerfile, agent
        for ignore in (".gcloudignore", ".dockerignore"):
            assert ".env" in (folder / ignore).read_text().split(), f"{agent}/{ignore}"


def test_agent_engine_requirements_match_root_lock():
    source = (ROOT / "deploy" / "deploy_orchestrator.py").read_text()
    block = re.search(r"REQUIREMENTS = \[(.*?)\]\n", source, re.S).group(1)
    pins = _pins(block)
    root = _root_versions()
    assert pins and all(root.get(n) == v for n, v in pins.items()), pins
