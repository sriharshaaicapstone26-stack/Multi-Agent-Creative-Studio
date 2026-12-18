"""Offline checks for the Critic: review tool, guard, and the full ADK callback flow."""

from __future__ import annotations

import asyncio
from typing import AsyncGenerator

import pytest
from google.adk.agents import Agent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import InMemoryRunner
from google.adk.tools import FunctionTool
from google.genai import types

from critic import guard
from critic import image_review_tool as rt
from critic.verdict import APPROVED, NEEDS_REVISION, NOT_REVIEWED, decide, parse_verdict

U1 = "gs://bkt/campaign-images/caption1_streak-aa.png"
U2 = "gs://bkt/campaign-images/caption2_slump-bb.jpg"


def fake_review(score, status=None, what="Sharp", issues="None", sugg="None"):
    return rt._GeminiReview(score=score, approval_status=status or ("APPROVED" if score >= 7 else "NEEDS_REVISION"),
                            what_works=what, issues=issues, suggestions=sugg)


# ---- review_image -------------------------------------------------------------------

def test_status_is_derived_from_score_not_model_label(monkeypatch):
    monkeypatch.setattr(rt, "_call_gemini", lambda uri, prompt: fake_review(8, "NEEDS_REVISION"))
    r = rt.review_image(U1, "Visual 1", "EcoFlow brief")
    assert r["status"] == "success" and r["score"] == 8 and r["approval_status"] == "APPROVED"
    monkeypatch.setattr(rt, "_call_gemini", lambda uri, prompt: fake_review(5, "APPROVED"))
    assert rt.review_image(U1, "Visual 1", "x")["approval_status"] == "NEEDS_REVISION"


def test_review_returns_plain_dict_with_uri(monkeypatch):
    monkeypatch.setattr(rt, "_call_gemini", lambda uri, prompt: fake_review(9))
    r = rt.review_image(U1, "Visual 1", "ctx")
    assert isinstance(r, dict) and r["gcs_uri"] == U1 and "error" not in r


def test_review_errors_are_reported(monkeypatch):
    def boom(uri, prompt):
        raise PermissionError("403 no access to bucket")
    monkeypatch.setattr(rt, "_call_gemini", boom)
    r = rt.review_image(U1, "Visual 1", "ctx")
    assert r["status"] == "error" and "403" in r["error"]
    assert rt.review_image("https://x/y.png", "v", "c")["status"] == "error"


def test_mime_for():
    assert rt.mime_for(U2) == "image/jpeg" and rt.mime_for(U1) == "image/png"
    assert rt.mime_for("gs://b/noext") == "image/png"


# ---- guard (pure) -------------------------------------------------------------------

def test_find_gcs_uris_handles_markdown_and_duplicates():
    text = f"- Generated: {U1}\nsee ({U2}). Again: `{U1}`"
    assert guard.find_gcs_uris(text) == [U1, U2]


def test_no_images_is_not_reviewed():
    sec, per = guard.visuals_from_reviews([], {})
    assert sec.status == NOT_REVIEWED and sec.score is None and per == ""


def test_lowest_score_wins_and_any_failure_fails():
    reviews = {U1: {"status": "success", "score": 9, "concept_name": "Visual 1", "what_works": "Great"},
               U2: {"status": "success", "score": 5, "concept_name": "Visual 2", "issues": "Blurry",
                    "suggestions": "Sharper focus"}}
    sec, per = guard.visuals_from_reviews([U1, U2], reviews)
    assert sec.score == 5 and sec.status == NEEDS_REVISION
    assert per == "Visual 1 = 9/10 APPROVED; Visual 2 = 5/10 NEEDS_REVISION"
    assert "Visual 2: Blurry" in sec.fields["issues"]


def test_review_error_fails_visuals():
    sec, per = guard.visuals_from_reviews([U1], {U1: {"status": "error", "error": "403"}})
    assert sec.status == NEEDS_REVISION and "review failed" in per


MODEL_SAYS_ALL_GOOD = """**POSTS REVIEW:**
- Score: 8/10
- Status: APPROVED
- What Works: Hooks land.
- Issues: None
- Suggestions: None

**VISUALS REVIEW:**
- Score: 9/10
- Status: APPROVED
- What Works: Lovely.
- Issues: None
- Suggestions: None

**OVERALL ASSESSMENT:**
- All Approved: YES
- Priority Revisions: None
- Overall Score: 9/10
"""


def test_normalize_overrides_model_with_tool_results():
    reviews = {U1: {"status": "success", "score": 4, "concept_name": "Visual 1",
                    "issues": "Hands distorted", "suggestions": "Hide hands"}}
    text = guard.normalize_verdict(MODEL_SAYS_ALL_GOOD, [U1], reviews)
    v = parse_verdict(text)
    assert v.visuals.score == 4 and v.visuals.status == NEEDS_REVISION
    d = decide(v)
    assert not d.approved and d.revise_visuals and not d.revise_posts
    assert "Hide hands" in v.priority


def test_normalize_enforces_posts_threshold():
    text = guard.normalize_verdict(MODEL_SAYS_ALL_GOOD.replace("- Score: 8/10", "- Score: 6/10"), [], {})
    v = parse_verdict(text)
    assert v.posts.status == NEEDS_REVISION and v.visuals.status == NOT_REVIEWED
    assert decide(v).revise_posts


def test_normalize_garbage_is_still_parseable_and_not_approved():
    v = parse_verdict(guard.normalize_verdict("I think it's fine.", [], {}))
    assert not decide(v).approved


# ---- full ADK flow with a scripted fake model ------------------------------------------

class ScriptedLlm(BaseLlm):
    """Turn 1: reviews only U1. Turn 2: claims everything is approved."""
    model: str = "scripted"
    turns: list = []

    async def generate_content_async(self, llm_request, stream=False) -> AsyncGenerator[LlmResponse, None]:
        i = len([c for c in llm_request.contents if c.role == "model"])
        yield self.turns[min(i, len(self.turns) - 1)]


def call(name, args):
    return LlmResponse(content=types.Content(role="model", parts=[
        types.Part(function_call=types.FunctionCall(name=name, args=args))]))


def say(text):
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(text=text)]))


def run_critic(messages, turns, monkeypatch, scores):
    """Run one or more messages through ONE session; returns (final texts, tool calls)."""
    if isinstance(messages, str):
        messages = [messages]
    monkeypatch.setattr(rt, "_call_gemini", lambda uri, prompt: fake_review(scores[uri]))
    llm = ScriptedLlm(turns=turns)
    agent = Agent(name="critic", model=llm, instruction="test", tools=[FunctionTool(func=rt.review_image)],
                  before_agent_callback=guard.before_agent, after_tool_callback=guard.after_tool,
                  after_model_callback=guard.after_model)

    async def go():
        runner = InMemoryRunner(agent=agent, app_name="t")
        s = await runner.session_service.create_session(app_name="t", user_id="u")
        finals, calls = [], []
        for message in messages:
            final = ""
            async for ev in runner.run_async(user_id="u", session_id=s.id, new_message=types.Content(
                    role="user", parts=[types.Part(text=message)])):
                calls += [c.name for c in ev.get_function_calls() or []]
                if ev.is_final_response() and ev.content and ev.content.parts:
                    final = "".join(p.text or "" for p in ev.content.parts)
            finals.append(final)
        return finals, calls
    finals, calls = asyncio.run(go())
    return (finals[0] if len(finals) == 1 else finals), calls


def test_flow_reviews_skipped_image_and_corrects_verdict(monkeypatch):
    message = f"CAPTIONS:\n...\n\nIMAGES:\n- Visual 1: {U1}\n- Visual 2: {U2}"
    turns = [call("review_image", {"gcs_uri": U1, "concept_name": "Visual 1", "campaign_context": "x"}),
             say(MODEL_SAYS_ALL_GOOD)]
    final, calls = run_critic(message, turns, monkeypatch, {U1: 9, U2: 5})
    assert calls == ["review_image"]          # the model only reviewed U1...
    v = parse_verdict(final)
    assert v.parsed
    assert v.visuals.fields["per image"] == "Visual 1 = 9/10 APPROVED; Visual 2 = 5/10 NEEDS_REVISION"
    assert v.visuals.status == NEEDS_REVISION and v.all_approved is False   # ...the guard caught U2
    assert decide(v).revise_visuals


def test_flow_without_images_is_not_reviewed(monkeypatch):
    final, calls = run_critic("CAPTIONS:\n...", [say(MODEL_SAYS_ALL_GOOD)], monkeypatch, {})
    v = parse_verdict(final)
    assert calls == [] and v.visuals.status == NOT_REVIEWED and decide(v).approved


def test_flow_each_invocation_starts_clean(monkeypatch):
    """Round 2 in the same session (no images) must not reuse round 1's image review."""

    class TwoRounds(ScriptedLlm):
        async def generate_content_async(self, llm_request, stream=False):
            last_user = [c for c in llm_request.contents if c.role == "user"][-1]
            text = "".join(p.text or "" for p in last_user.parts)
            if "IMAGES" in text and not any(p.function_response for p in last_user.parts):
                yield call("review_image", {"gcs_uri": U1, "concept_name": "Visual 1", "campaign_context": "x"})
            else:
                yield say(MODEL_SAYS_ALL_GOOD)

    monkeypatch.setattr(rt, "_call_gemini", lambda uri, prompt: fake_review(4))
    agent = Agent(name="critic", model=TwoRounds(), instruction="test",
                  tools=[FunctionTool(func=rt.review_image)], before_agent_callback=guard.before_agent,
                  after_tool_callback=guard.after_tool, after_model_callback=guard.after_model)

    async def go():
        runner = InMemoryRunner(agent=agent, app_name="t")
        s = await runner.session_service.create_session(app_name="t", user_id="u")
        finals = []
        for message in (f"IMAGES:\n{U1}", "CAPTIONS only, revised."):
            final = ""
            async for ev in runner.run_async(user_id="u", session_id=s.id, new_message=types.Content(
                    role="user", parts=[types.Part(text=message)])):
                if ev.is_final_response() and ev.content and ev.content.parts:
                    final = "".join(p.text or "" for p in ev.content.parts)
            finals.append(final)
        return finals

    round1, round2 = asyncio.run(go())
    assert parse_verdict(round1).visuals.score == 4
    v2 = parse_verdict(round2)
    assert v2.visuals.status == NOT_REVIEWED, round2   # round-1 review did not leak


def test_real_agent_wiring():
    from critic.agent import SYSTEM_INSTRUCTION, root_agent
    assert root_agent.model == "test-model"
    assert root_agent.before_agent_callback is guard.before_agent
    assert root_agent.after_model_callback is guard.after_model
    assert "{" not in SYSTEM_INSTRUCTION and "}" not in SYSTEM_INSTRUCTION


# ---- unsupported product claims (Phase 7) ------------------------------------------------

from critic.verdict import Section as _Section, has_unsupported_claims  # noqa: E402

WITH_CLAIMS = MODEL_SAYS_ALL_GOOD.replace(
    "- Status: APPROVED\n- What Works: Hooks land.",
    '- Status: APPROVED\n- Unsupported Claims: Caption 2: "syncs with Apple Watch"\n- What Works: Hooks land.')


@pytest.mark.parametrize("value,expected", [
    ("None", False), ("none.", False), ("N/A", False), ("", False), ("None found", False),
    ('Caption 2: "syncs with Apple Watch"', True),
])
def test_has_unsupported_claims(value, expected):
    assert has_unsupported_claims(_Section(8, APPROVED, {"unsupported claims": value})) is expected


def test_unsupported_claims_force_posts_revision_even_if_model_approved():
    v = parse_verdict(guard.normalize_verdict(WITH_CLAIMS, [], {}))
    assert v.posts.status == NEEDS_REVISION and v.posts.score == 6       # was 8/10 APPROVED
    assert v.posts.fields["issues"].startswith('Unsupported claims: Caption 2: "syncs with Apple Watch"')
    d = decide(v)
    assert not d.approved and d.revise_posts and not d.revise_visuals


def test_no_claims_keeps_approval_and_renders_field():
    text = guard.normalize_verdict(MODEL_SAYS_ALL_GOOD, [], {})
    assert "- Unsupported Claims: None" in text
    assert decide(parse_verdict(text)).approved


def test_instructions_cover_claims():
    from copywriter.agent import SYSTEM_INSTRUCTION as copy_instr
    from critic.agent import SYSTEM_INSTRUCTION as critic_instr
    assert "Do not invent product facts" in copy_instr and "haptics" in copy_instr
    assert "- Unsupported Claims:" in critic_instr and "score is at most 6" in critic_instr
