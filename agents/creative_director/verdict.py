"""The Critic's verdict grammar: parse it, decide on it, render it canonically.

The orchestrator reads the Critic's reply programmatically to decide whether to loop,
so this module is the single definition of that contract. Two copies exist (critic/ and
creative_director/) because each agent is built from its own folder;
tests/test_verdict_copies.py keeps them identical.

Canonical format:

    **POSTS REVIEW:**
    - Score: 7/10
    - Status: APPROVED
    - What Works: ...
    - Issues: ...
    - Suggestions: ...

    **VISUALS REVIEW:**
    - Score: 6/10            (or N/A)
    - Status: NEEDS_REVISION (or APPROVED / NOT_REVIEWED)
    - Per Image: Visual 1 = 8/10 APPROVED; Visual 2 = 5/10 NEEDS_REVISION
    - What Works: ...
    - Issues: ...
    - Suggestions: ...

    **OVERALL ASSESSMENT:**
    - All Approved: NO
    - Priority Revisions: ...
    - Overall Score: 6/10

Decision rules (fail-closed: anything unclear is NOT approved):
- A section is approved only if its Status is APPROVED and its score is >= APPROVAL_THRESHOLD.
- VISUALS NOT_REVIEWED (no images) counts as approved.
- The campaign is approved only if the verdict parsed, both sections are approved and
  "All Approved" says YES.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

APPROVAL_THRESHOLD = 7
APPROVED, NEEDS_REVISION, NOT_REVIEWED = "APPROVED", "NEEDS_REVISION", "NOT_REVIEWED"
_STATUSES = (APPROVED, NEEDS_REVISION, NOT_REVIEWED)
_SECTION_NAMES = ("POSTS REVIEW", "VISUALS REVIEW", "OVERALL ASSESSMENT")


@dataclass
class Section:
    score: int | None = None          # None = N/A or missing
    status: str | None = None         # one of _STATUSES, or None if missing/garbled
    fields: dict[str, str] = field(default_factory=dict)

    def approved(self, allow_not_reviewed: bool = False) -> bool:
        if allow_not_reviewed and self.status == NOT_REVIEWED:
            return True
        return (self.status == APPROVED and self.score is not None
                and self.score >= APPROVAL_THRESHOLD)


@dataclass
class Verdict:
    posts: Section | None = None
    visuals: Section | None = None
    all_approved: bool | None = None
    priority: str = ""
    overall_score: int | None = None
    errors: list[str] = field(default_factory=list)

    @property
    def parsed(self) -> bool:
        return not self.errors


@dataclass
class Decision:
    approved: bool
    revise_posts: bool
    revise_visuals: bool
    reason: str


# ---- parsing ------------------------------------------------------------------

_HEADER = re.compile(
    r"^\s*(?:#{1,6}\s*)?\**\s*(POSTS REVIEW|VISUALS REVIEW|OVERALL ASSESSMENT)\s*:?\s*\**\s*:?\s*$",
    re.IGNORECASE | re.MULTILINE,
)
_FIELD = re.compile(r"^\s*[-*•]?\s*\**\s*([A-Za-z][A-Za-z ]+?)\s*\**\s*:\s*\**\s*(.*?)\s*$", re.MULTILINE)
_SCORE = re.compile(r"^\s*(\d{1,2})(?:\.\d+)?\s*(?:/\s*10)?\b")


def _parse_score(value: str) -> tuple[int | None, bool]:
    """(score, ok). N/A -> (None, True); garbage -> (None, False)."""
    v = value.strip().strip("[]*` ")
    if v.upper() in ("N/A", "NA"):
        return None, True
    m = _SCORE.match(v)
    if not m:
        return None, False
    n = int(m.group(1))
    return (n, True) if 1 <= n <= 10 else (None, False)


def _parse_status(value: str) -> str | None:
    v = value.strip().strip("[]*` ").upper().replace(" ", "_").replace("-", "_")
    # Negated approval ("NOT APPROVED", "UNAPPROVED") contains the word APPROVED: never
    # let it read as approval. Treat as unreadable (fail-closed).
    if re.search(r"(NOT|UN|DIS)_?APPROVED", v):
        return None
    found = [s for s in _STATUSES if re.search(rf"(?<![A-Z_]){s}(?![A-Z_])", v)]
    # "APPROVED or NEEDS_REVISION" (template echoed back) is ambiguous: reject.
    if len(found) != 1:
        return None
    return found[0]


def _split_sections(text: str) -> dict[str, str]:
    heads = list(_HEADER.finditer(text or ""))
    out = {}
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        name = m.group(1).upper()
        if name in out:  # duplicate section: keep the first, flag later
            out[name + "#dup"] = text[m.end():end]
            continue
        out[name] = text[m.end():end]
    return out


def _fields(block: str) -> dict[str, str]:
    return {m.group(1).strip().lower(): m.group(2).strip() for m in _FIELD.finditer(block)}


def _parse_review(block: str, name: str, errors: list[str], allow_na: bool) -> Section:
    f = _fields(block)
    sec = Section(fields=f)
    score, ok = _parse_score(f.get("score", ""))
    if not ok or (score is None and not allow_na):
        errors.append(f"{name}: unreadable score {f.get('score')!r}")
    sec.score = score
    sec.status = _parse_status(f.get("status", ""))
    if sec.status is None:
        errors.append(f"{name}: unreadable status {f.get('status')!r}")
    elif sec.status == NOT_REVIEWED and name == "POSTS REVIEW":
        errors.append("POSTS REVIEW: NOT_REVIEWED is not allowed for posts")
    return sec


def parse_verdict(text: str) -> Verdict:
    v = Verdict()
    sections = _split_sections(text or "")
    for name in _SECTION_NAMES:
        if name not in sections:
            v.errors.append(f"missing section {name}")
        if name + "#dup" in sections:
            v.errors.append(f"duplicate section {name}")
    if "POSTS REVIEW" in sections:
        v.posts = _parse_review(sections["POSTS REVIEW"], "POSTS REVIEW", v.errors, allow_na=False)
    if "VISUALS REVIEW" in sections:
        v.visuals = _parse_review(sections["VISUALS REVIEW"], "VISUALS REVIEW", v.errors, allow_na=True)
    if "OVERALL ASSESSMENT" in sections:
        f = _fields(sections["OVERALL ASSESSMENT"])
        aa = f.get("all approved", "").strip("[]*` ").upper()
        v.all_approved = True if aa == "YES" else False if aa == "NO" else None
        if v.all_approved is None:
            v.errors.append(f"OVERALL ASSESSMENT: unreadable All Approved {f.get('all approved')!r}")
        v.priority = f.get("priority revisions", "")
        v.overall_score, _ = _parse_score(f.get("overall score", ""))
    return v


# ---- deciding --------------------------------------------------------------------

def decide(v: Verdict) -> Decision:
    """What the orchestrator should do next. Fail-closed."""
    if not v.parsed or v.posts is None or v.visuals is None:
        return Decision(False, False, False, "verdict unparseable: " + "; ".join(v.errors))
    posts_ok = v.posts.approved()
    visuals_ok = v.visuals.approved(allow_not_reviewed=True)
    if posts_ok and visuals_ok and v.all_approved:
        return Decision(True, False, False, "approved")
    reason = []
    if not posts_ok:
        reason.append(f"posts {v.posts.status} {v.posts.score}/10")
    if not visuals_ok:
        reason.append(f"visuals {v.visuals.status} {v.visuals.score}/10")
    if posts_ok and visuals_ok and not v.all_approved:
        reason.append("All Approved is NO although both sections pass")
    return Decision(False, revise_posts=not posts_ok, revise_visuals=not visuals_ok,
                    reason="; ".join(reason))


# ---- rendering ---------------------------------------------------------------------

def _score_text(score: int | None) -> str:
    return "N/A" if score is None else f"{score}/10"


def render_verdict(posts: Section, visuals: Section, priority: str, per_image: str = "") -> str:
    """Canonical text. All Approved and Overall Score are computed, never copied."""
    all_ok = posts.approved() and visuals.approved(allow_not_reviewed=True)
    scores = [s for s in (posts.score, visuals.score) if s is not None]
    overall = min(scores) if scores else None

    def block(title: str, sec: Section, extra: str = "") -> list[str]:
        lines = [f"**{title}:**", f"- Score: {_score_text(sec.score)}", f"- Status: {sec.status}"]
        if extra:
            lines.append(f"- Per Image: {extra}")
        if title == "POSTS REVIEW":
            lines.append(f"- Unsupported Claims: {sec.fields.get('unsupported claims') or 'None'}")
        for key in ("what works", "issues", "suggestions"):
            lines.append(f"- {key.title()}: {sec.fields.get(key) or 'None'}")
        return lines

    lines = block("POSTS REVIEW", posts) + [""] + block("VISUALS REVIEW", visuals, per_image) + [""]
    lines += [
        "**OVERALL ASSESSMENT:**",
        f"- All Approved: {'YES' if all_ok else 'NO'}",
        f"- Priority Revisions: {'None' if all_ok else (priority or 'See issues above')}",
        f"- Overall Score: {_score_text(overall)}",
    ]
    return "\n".join(lines)


def enforce_status(sec: Section) -> Section:
    """Make status agree with score. Either signal of a problem wins (fail-closed)."""
    if sec.status == NOT_REVIEWED:
        return sec
    if sec.score is None or sec.score < APPROVAL_THRESHOLD or sec.status != APPROVED:
        sec.status = NEEDS_REVISION
    return sec


_NONE_VALUES = {"", "none", "n/a", "na", "no", "none found", "-"}


def has_unsupported_claims(sec: Section | None) -> bool:
    """True if the POSTS review lists claims not backed by the brief or research."""
    if sec is None:
        return False
    value = sec.fields.get("unsupported claims", "").strip().strip(".*` ").lower()
    return value not in _NONE_VALUES


def status_from_reviews(scores: list[int]) -> str:
    """APPROVED only if every score clears the threshold (lowest score wins)."""
    return APPROVED if scores and min(scores) >= APPROVAL_THRESHOLD else NEEDS_REVISION
