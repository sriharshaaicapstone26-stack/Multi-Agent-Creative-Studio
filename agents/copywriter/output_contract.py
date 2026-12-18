"""The Copywriter's output contract, as code.

Format (the skill's format, plus the tone in the heading so tones are checkable):

    **Caption 1 (Inspirational): Theme Title**
    Hook line...
    Body...
    .
    #tag1 #tag2 #tag3 #tag4 #tag5
    CTA: One specific call to action

Used by unit tests and scripts/verify_copywriter.py. The Critic and the orchestrator
rely on the same "**Caption N (Tone): Title**" headings to address captions by number.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

EXPECTED_CAPTIONS = 3
HASHTAGS_MIN, HASHTAGS_MAX = 5, 10
MAX_CAPTION_CHARS = 2200
GENERIC_OPENERS = ("are you ready", "introducing", "we are excited", "we're excited")

_HEADING = re.compile(
    r"^\s*\**\s*Caption\s+(?P<num>\d+)\s*\((?P<tone>[^)]+)\)\s*:\s*(?P<title>.+?)\s*\**\s*$",
    re.IGNORECASE | re.MULTILINE,
)
_HASHTAG = re.compile(r"(?<![\w#])#[A-Za-z0-9_]+")
_CTA = re.compile(r"^\s*\**\s*CTA\s*\**\s*:\s*\**\s*(?P<cta>.+?)\s*$", re.IGNORECASE | re.MULTILINE)


@dataclass
class Caption:
    number: int
    tone: str
    title: str
    body: str
    hashtags: list[str]
    ctas: list[str]

    @property
    def hook(self) -> str:
        for line in self.body.splitlines():
            if line.strip() and not line.strip().startswith("#"):
                return line.strip()
        return ""


@dataclass
class ContractResult:
    captions: list[Caption] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    def summary(self) -> str:
        if self.ok:
            tones = ", ".join(c.tone for c in self.captions)
            return f"OK: {len(self.captions)} captions, distinct tones ({tones})"
        return "FAIL: " + "; ".join(self.problems)


def parse_captions(text: str) -> list[Caption]:
    text = text or ""
    heads = list(_HEADING.finditer(text))
    captions = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        block = text[m.end():end]
        ctas = [c.group("cta").strip("* ") for c in _CTA.finditer(block)]
        body = _CTA.sub("", block).strip()
        captions.append(Caption(
            number=int(m.group("num")),
            tone=m.group("tone").strip(),
            title=m.group("title").strip("* "),
            body=body,
            hashtags=_HASHTAG.findall(block),
            ctas=ctas,
        ))
    return captions


def validate_copywriter_output(text: str) -> ContractResult:
    result = ContractResult(captions=parse_captions(text))
    caps = result.captions
    if len(caps) != EXPECTED_CAPTIONS:
        result.problems.append(f"expected {EXPECTED_CAPTIONS} captions, found {len(caps)}")
    if [c.number for c in caps] != list(range(1, len(caps) + 1)):
        result.problems.append("captions not numbered 1..N in order")
    tones = [c.tone.lower() for c in caps]
    if len(set(tones)) != len(tones):
        result.problems.append(f"tones repeat: {', '.join(c.tone for c in caps)}")
    for c in caps:
        label = f"caption {c.number}"
        if not HASHTAGS_MIN <= len(c.hashtags) <= HASHTAGS_MAX:
            result.problems.append(f"{label}: {len(c.hashtags)} hashtags (need {HASHTAGS_MIN}-{HASHTAGS_MAX})")
        if len(c.ctas) != 1:
            result.problems.append(f"{label}: {len(c.ctas)} CTA lines (need exactly 1)")
        if len(c.body) > MAX_CAPTION_CHARS:
            result.problems.append(f"{label}: {len(c.body)} chars (max {MAX_CAPTION_CHARS})")
        if not c.hook:
            result.problems.append(f"{label}: no hook line")
        elif c.hook.lower().lstrip("*\"' ").startswith(GENERIC_OPENERS):
            result.problems.append(f"{label}: generic opener in hook")
    return result
