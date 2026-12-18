"""Every agent ships its own settings.py (separate Cloud Run build contexts).
Keep the copies identical so a fix in one is a fix in all."""

from pathlib import Path

AGENTS = Path(__file__).resolve().parents[1] / "agents"


def test_settings_copies_are_identical():
    copies = sorted(AGENTS.glob("*/settings.py"))
    assert copies, "no settings.py found"
    first = copies[0].read_text()
    different = [str(p.relative_to(AGENTS)) for p in copies[1:] if p.read_text() != first]
    assert not different, f"settings.py differs from {copies[0].relative_to(AGENTS)}: {different}"
