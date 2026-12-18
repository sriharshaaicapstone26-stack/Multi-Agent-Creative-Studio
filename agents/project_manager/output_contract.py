"""The Project Manager's output contract: five labelled sections, always.

The text timeline is the primary deliverable and must exist whether or not Notion is
configured or working.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

SECTIONS = ("Project Timeline", "Task List", "Budget Breakdown", "Milestones", "Notion Status")
_DATE = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? \d{1,2}(?:, \d{4})?)\b")


@dataclass
class ContractResult:
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    def summary(self) -> str:
        return "OK: five sections, dated timeline, task table" if self.ok else "FAIL: " + "; ".join(self.problems)


def _section(text: str, name: str) -> str | None:
    m = re.search(rf"^\s*(?:#{{1,6}}\s*)?\**\s*{re.escape(name)}\s*:?\s*\**\s*:?", text, re.I | re.M)
    if not m:
        return None
    rest = text[m.end():]
    nxt = [re.search(rf"^\s*(?:#{{1,6}}\s*)?\**\s*{re.escape(s)}\s*:?\s*\**", rest, re.I | re.M)
           for s in SECTIONS if s != name]
    ends = [n.start() for n in nxt if n]
    return rest[:min(ends)] if ends else rest


def validate_pm_output(text: str) -> ContractResult:
    r = ContractResult()
    blocks = {s: _section(text or "", s) for s in SECTIONS}
    r.problems += [f"missing section {s}" for s, b in blocks.items() if b is None]
    timeline = blocks.get("Project Timeline") or ""
    if blocks.get("Project Timeline") is not None and len(_DATE.findall(timeline)) < 2:
        r.problems.append("Project Timeline has fewer than 2 dates")
    tasks = blocks.get("Task List") or ""
    rows = [ln for ln in tasks.splitlines() if ln.count("|") >= 3 and not re.match(r"^\s*\|?\s*:?-{3,}", ln)]
    if blocks.get("Task List") is not None and len(rows) < 4:  # header + at least 3 tasks
        r.problems.append(f"Task List has {max(len(rows) - 1, 0)} task rows (need >= 3)")
    status = (blocks.get("Notion Status") or "").strip()
    if blocks.get("Notion Status") is not None and not status:
        r.problems.append("Notion Status is empty")
    return r
