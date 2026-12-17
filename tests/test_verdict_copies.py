"""critic/ and creative_director/ each ship verdict.py (separate build contexts).
The orchestrator must parse exactly the grammar the Critic emits: keep them identical."""

from pathlib import Path

AGENTS = Path(__file__).resolve().parents[1] / "agents"


def test_verdict_copies_are_identical():
    a = (AGENTS / "critic" / "verdict.py").read_text()
    b = (AGENTS / "creative_director" / "verdict.py").read_text()
    assert a == b, "critic/verdict.py and creative_director/verdict.py differ: copy one over the other"
