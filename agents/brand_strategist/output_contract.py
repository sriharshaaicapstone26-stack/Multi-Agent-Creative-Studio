"""The Brand Strategist's output contract, as code.

The instruction tells the model to produce four labelled sections and no copy.
This module checks that it did. It is used by unit tests and by
scripts/verify_strategist.py; the orchestrator relies on the same headings
when it forwards RESEARCH downstream.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

SECTIONS: tuple[str, ...] = (
    "Audience Insights",
    "Competitive Analysis",
    "Trending Topics",
    "Key Strategic Insights",
)

# Signs the Strategist drifted into the Copywriter's or Designer's job.
# Hashtags alone are NOT drift: trending hashtags are legitimate research.
_DRIFT_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\bcaption\s*(?:#?\d|option|variation|draft)", "caption drafts"),
    (r"^\s*(?:#{1,6}\s*)?\**\s*(?:sample |draft )?captions?\s*:?\**\s*$", "caption section"),
    (r"\b(?:image|visual|design)\s+prompts?\b", "image prompts"),
)


def _heading_regex(section: str) -> re.Pattern[str]:
    # Accept "**Audience Insights:**", "## Audience Insights", "Audience Insights:".
    return re.compile(
        rf"^\s*(?:#{{1,6}}\s*)?\**\s*{re.escape(section)}\s*:?\s*\**\s*:?",
        re.IGNORECASE | re.MULTILINE,
    )


@dataclass
class ContractResult:
    missing_sections: list[str] = field(default_factory=list)
    out_of_order: bool = False
    drift: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.missing_sections and not self.out_of_order and not self.drift

    def summary(self) -> str:
        if self.ok:
            return "OK: four sections in order, no copy or design drift"
        parts = []
        if self.missing_sections:
            parts.append(f"missing sections: {', '.join(self.missing_sections)}")
        if self.out_of_order:
            parts.append("sections out of order")
        if self.drift:
            parts.append(f"scope drift: {', '.join(self.drift)}")
        return "FAIL: " + "; ".join(parts)


def validate_strategist_output(text: str) -> ContractResult:
    result = ContractResult()
    positions = []
    for section in SECTIONS:
        match = _heading_regex(section).search(text or "")
        if match is None:
            result.missing_sections.append(section)
        else:
            positions.append(match.start())
    if not result.missing_sections and positions != sorted(positions):
        result.out_of_order = True
    for pattern, label in _DRIFT_PATTERNS:
        if re.search(pattern, text or "", re.IGNORECASE | re.MULTILINE):
            result.drift.append(label)
    return result
