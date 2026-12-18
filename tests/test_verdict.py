"""The verdict contract the orchestrator depends on. Fail-closed in every ambiguous case."""

from __future__ import annotations

import pytest

from critic.verdict import (APPROVED, NEEDS_REVISION, NOT_REVIEWED, Section, decide,
                            parse_verdict, render_verdict)

APPROVED_TEXT = """**POSTS REVIEW:**
- Score: 8/10
- Status: APPROVED
- What Works: Strong hooks.
- Issues: None
- Suggestions: None

**VISUALS REVIEW:**
- Score: 7/10
- Status: APPROVED
- Per Image: Visual 1 = 8/10 APPROVED; Visual 2 = 7/10 APPROVED
- What Works: On brand.
- Issues: None
- Suggestions: None

**OVERALL ASSESSMENT:**
- All Approved: YES
- Priority Revisions: None
- Overall Score: 7/10
"""


def sub(old, new, text=APPROVED_TEXT):
    assert old in text
    return text.replace(old, new, 1)


def test_approved():
    d = decide(parse_verdict(APPROVED_TEXT))
    assert d.approved and not d.revise_posts and not d.revise_visuals


def test_posts_need_revision_routes_to_copywriter():
    text = sub("- Score: 8/10\n- Status: APPROVED", "- Score: 5/10\n- Status: NEEDS_REVISION")
    text = sub("All Approved: YES", "All Approved: NO", text)
    d = decide(parse_verdict(text))
    assert not d.approved and d.revise_posts and not d.revise_visuals


def test_visuals_need_revision_routes_to_designer():
    text = sub("- Score: 7/10\n- Status: APPROVED", "- Score: 4/10\n- Status: NEEDS_REVISION")
    d = decide(parse_verdict(sub("All Approved: YES", "All Approved: NO", text)))
    assert not d.approved and d.revise_visuals and not d.revise_posts


def test_not_reviewed_visuals_count_as_approved():
    text = sub("- Score: 7/10\n- Status: APPROVED", "- Score: N/A\n- Status: NOT_REVIEWED")
    assert decide(parse_verdict(text)).approved


@pytest.mark.parametrize("old,new,why", [
    ("- Status: APPROVED\n- What Works: Strong", "- Status: NOT APPROVED\n- What Works: Strong", "negated approval"),
    ("- Status: APPROVED\n- What Works: Strong", "- Status: APPROVED or NEEDS_REVISION\n- What Works: Strong", "template echoed"),
    ("**VISUALS REVIEW:**", "**VISUALS:**", "missing section"),
    ("- Score: 8/10", "- Score: great", "garbled score"),
    ("- Score: 8/10", "- Score: 11/10", "score out of range"),
    ("All Approved: YES", "All Approved: Probably", "garbled All Approved"),
    ("- Score: 8/10\n- Status: APPROVED", "- Score: N/A\n- Status: APPROVED", "posts cannot be N/A"),
])
def test_ambiguous_verdicts_fail_closed(old, new, why):
    d = decide(parse_verdict(sub(old, new)))
    assert not d.approved, why
    assert d.reason.startswith("verdict unparseable"), why


def test_low_score_with_approved_label_is_not_approved():
    d = decide(parse_verdict(sub("- Score: 8/10", "- Score: 6/10")))
    assert not d.approved and d.revise_posts


def test_all_approved_no_blocks_even_if_sections_pass():
    d = decide(parse_verdict(sub("All Approved: YES", "All Approved: NO")))
    assert not d.approved and "All Approved is NO" in d.reason


def test_duplicate_section_fails_closed():
    assert not decide(parse_verdict(APPROVED_TEXT + "\n**POSTS REVIEW:**\n- Score: 2/10\n- Status: NEEDS_REVISION\n")).approved


def test_markdown_variants_parse():
    text = (APPROVED_TEXT.replace("**POSTS REVIEW:**", "## POSTS REVIEW")
            .replace("- Score: 8/10", "- **Score:** [8/10]")
            .replace("- Status: APPROVED\n- What Works: Strong", "* Status: **APPROVED** ✓\n- What Works: Strong"))
    assert decide(parse_verdict(text)).approved


def test_empty_or_prose_reply_fails_closed():
    for text in ("", "Looks great to me, ship it!"):
        assert not decide(parse_verdict(text)).approved


def test_render_round_trips_and_computes_overall():
    posts = Section(8, APPROVED, {"what works": "Hooks", "issues": "None", "suggestions": "None"})
    visuals = Section(5, NEEDS_REVISION, {"issues": "Blurry", "suggestions": "Sharper"})
    text = render_verdict(posts, visuals, "Fix visual 2", "Visual 1 = 8/10 APPROVED; Visual 2 = 5/10 NEEDS_REVISION")
    v = parse_verdict(text)
    assert v.parsed and v.all_approved is False and v.overall_score == 5
    assert v.visuals.fields["per image"].startswith("Visual 1 = 8/10")
    assert decide(v).revise_visuals


def test_render_not_reviewed():
    posts = Section(9, APPROVED, {})
    text = render_verdict(posts, Section(None, NOT_REVIEWED, {}), "")
    assert "- Score: N/A\n- Status: NOT_REVIEWED" in text and "All Approved: YES" in text
    assert decide(parse_verdict(text)).approved
