"""Orchestrator rules: context envelope, order gates, verdict gate, owner-aware revisions, cap."""

from __future__ import annotations

import asyncio
from typing import AsyncGenerator

from google.adk.agents import Agent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import InMemoryRunner
from google.adk.tools.agent_tool import AgentTool
from google.genai import types

from creative_director import orchestration as o

U1, U2 = "gs://bkt/campaign-images/caption1-a.png", "gs://bkt/campaign-images/caption2-b.png"
RESEARCH = "**Audience Insights:**\n- likes streaks"
CAPTIONS = "**Caption 1 (Inspirational): Streak**\nYou track steps.\n.\n#a #b #c #d #e\nCTA: Save this."
DESIGNS = f"**Visual 1 (Caption 1): Morning**\n- Generated: {U1}\n**Visual 2 (Caption 2): Desk**\n- Generated: {U2}"


def verdict(posts=(8, "APPROVED"), visuals=(8, "APPROVED")):
    ok = posts[0] >= 7 and posts[1] == "APPROVED" and visuals[0] >= 7 and visuals[1] == "APPROVED"
    return (f"**POSTS REVIEW:**\n- Score: {posts[0]}/10\n- Status: {posts[1]}\n- Issues: weak CTA\n\n"
            f"**VISUALS REVIEW:**\n- Score: {visuals[0]}/10\n- Status: {visuals[1]}\n- Issues: blurry\n\n"
            f"**OVERALL ASSESSMENT:**\n- All Approved: {'YES' if ok else 'NO'}\n- Priority Revisions: fix\n"
            f"- Overall Score: {min(posts[0], visuals[0])}/10")


class Tool:
    def __init__(self, name):
        self.name = name


class Ctx:
    def __init__(self):
        self.state = {}


def call(ctx, name, request="do it"):
    args = {"request": request}
    blocked = o.before_tool(Tool(name), args, ctx)
    return args, blocked


def reply(ctx, name, text):
    return o.after_tool(Tool(name), {}, ctx, text)


def run_to_critic(ctx):
    call(ctx, "brand_strategist", "EcoFlow brief"); reply(ctx, "brand_strategist", RESEARCH)
    call(ctx, "copywriter"); reply(ctx, "copywriter", CAPTIONS)
    call(ctx, "designer"); reply(ctx, "designer", DESIGNS)


# ---- order gates -----------------------------------------------------------------------

def test_out_of_order_calls_are_blocked():
    ctx = Ctx()
    assert "brand_strategist first" in call(ctx, "copywriter")[1]["result"]
    call(ctx, "brand_strategist", "brief"); reply(ctx, "brand_strategist", RESEARCH)
    assert "copywriter first" in call(ctx, "designer")[1]["result"]
    call(ctx, "copywriter"); reply(ctx, "copywriter", CAPTIONS)
    assert "designer first" in call(ctx, "critic")[1]["result"]
    assert "not APPROVED" in call(ctx, "project_manager")[1]["result"]


def test_non_specialist_tools_untouched():
    ctx = Ctx()
    args = {"gcs_uris": [U1]}
    assert o.before_tool(Tool("get_image_links"), args, ctx) is None and args == {"gcs_uris": [U1]}


# ---- context envelope ----------------------------------------------------------------

def test_requests_carry_context_forward():
    ctx = Ctx()
    call(ctx, "brand_strategist", "EcoFlow brief"); reply(ctx, "brand_strategist", RESEARCH)
    args, _ = call(ctx, "copywriter", "lean on streaks")
    assert args["request"].startswith("BRIEF:\nEcoFlow brief\n\nRESEARCH:\n**Audience Insights:**")
    assert "INSTRUCTIONS FROM CREATIVE DIRECTOR:\nlean on streaks" in args["request"]
    assert "CRITIC_FEEDBACK" not in args["request"]
    reply(ctx, "copywriter", CAPTIONS)
    args, _ = call(ctx, "designer")
    assert "CAPTIONS:\n**Caption 1" in args["request"] and "IMAGES:" not in args["request"]
    reply(ctx, "designer", DESIGNS)
    assert ctx.state[o.STATE_KEY]["images"] == [U1, U2]
    args, _ = call(ctx, "critic")
    assert f"IMAGES:\n- Visual 1: {U1}\n- Visual 2: {U2}" in args["request"]


def test_new_brief_starts_new_campaign():
    ctx = Ctx()
    run_to_critic(ctx)
    call(ctx, "brand_strategist", "Second brief")
    c = ctx.state[o.STATE_KEY]
    assert c["brief"] == "Second brief" and c["captions"] == "" and c["images"] == []


# ---- verdict gate and revisions ---------------------------------------------------------

def test_approved_unlocks_project_manager_with_full_context():
    ctx = Ctx()
    run_to_critic(ctx)
    call(ctx, "critic")
    out = reply(ctx, "critic", verdict())
    assert out["result"].endswith("ORCHESTRATOR DECISION: APPROVED. Next: call project_manager to plan the approved campaign.")
    args, blocked = call(ctx, "project_manager")
    assert blocked is None
    for section in ("BRIEF:", "CAPTIONS:", f"- Visual 2: {U2}", "CRITIC_FEEDBACK:\n**POSTS REVIEW:**"):
        assert section in args["request"]


def test_visuals_revision_is_owner_aware():
    ctx = Ctx()
    run_to_critic(ctx)
    call(ctx, "critic")
    out = reply(ctx, "critic", verdict(visuals=(5, "NEEDS_REVISION")))
    assert "Revision round 1 of 2. Next: call designer" in out["result"]
    assert "posts" in call(ctx, "copywriter")[1]["result"]          # posts were approved: blocked
    assert "not APPROVED" in call(ctx, "project_manager")[1]["result"]
    args, blocked = call(ctx, "designer", "sharper focus")
    assert blocked is None
    assert "CRITIC_FEEDBACK:\n**POSTS REVIEW:**" in args["request"] and f"- Visual 1: {U1}" in args["request"]


def test_both_flagged_routes_copywriter_then_designer():
    ctx = Ctx()
    run_to_critic(ctx)
    call(ctx, "critic")
    out = reply(ctx, "critic", verdict(posts=(5, "NEEDS_REVISION"), visuals=(4, "NEEDS_REVISION")))
    assert "Next: call copywriter then designer" in out["result"]
    args, blocked = call(ctx, "copywriter")
    assert blocked is None and "CAPTIONS:" in args["request"] and "CRITIC_FEEDBACK:" in args["request"]


def test_cap_stops_after_two_revision_rounds_and_never_plans():
    ctx = Ctx()
    run_to_critic(ctx)
    bad = verdict(visuals=(5, "NEEDS_REVISION"))
    for round_no in (1, 2):
        call(ctx, "critic")
        out = reply(ctx, "critic", bad)
        assert f"Revision round {round_no} of 2" in out["result"]
        assert call(ctx, "designer")[1] is None
        reply(ctx, "designer", DESIGNS)
    call(ctx, "critic")
    out = reply(ctx, "critic", bad)
    assert "cap reached" in out["result"] and "Do not call project_manager" in out["result"]
    for name in ("designer", "copywriter", "critic"):
        assert "cap reached" in call(ctx, name)[1]["result"]
    assert "not APPROVED" in call(ctx, "project_manager")[1]["result"]


def test_unreadable_verdict_fails_closed_and_asks_critic_again():
    ctx = Ctx()
    run_to_critic(ctx)
    call(ctx, "critic")
    out = reply(ctx, "critic", "Looks great, ship it!")
    assert "unreadable" in out["result"] and "call critic again" in out["result"]
    assert "call critic again" in call(ctx, "designer")[1]["result"]
    assert "not APPROVED" in call(ctx, "project_manager")[1]["result"]
    assert call(ctx, "critic")[1] is None


def test_blocked_results_are_not_stored():
    ctx = Ctx()
    call(ctx, "copywriter")
    assert o.after_tool(Tool("copywriter"), {}, ctx, {"result": "BLOCKED: x"}) is None
    assert ctx.state[o.STATE_KEY]["captions"] == ""


# ---- full campaign through real ADK with fake specialists ----------------------------------

class Scripted(BaseLlm):
    """Replies with the next scripted response each time it is called."""
    model: str = "scripted"
    script: list = []
    seen: list = []

    async def generate_content_async(self, llm_request, stream=False) -> AsyncGenerator[LlmResponse, None]:
        last = llm_request.contents[-1]
        self.seen.append("".join(
            (p.text or "") + (str(p.function_response.response) if p.function_response else "")
            for p in last.parts))
        yield self.script.pop(0)


def say(text):
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(text=text)]))


def tool_call(name, request="go"):
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(
        function_call=types.FunctionCall(name=name, args={"request": request}))]))


def specialist(name, *replies):
    llm = Scripted(script=[say(r) for r in replies], seen=[])
    return Agent(name=name, model=llm, instruction="x"), llm


def test_full_campaign_with_one_visual_revision():
    strategist, s_llm = specialist("brand_strategist", RESEARCH)
    copywriter, c_llm = specialist("copywriter", CAPTIONS)
    designer, d_llm = specialist("designer", DESIGNS, DESIGNS)
    critic, k_llm = specialist("critic", verdict(visuals=(5, "NEEDS_REVISION")), verdict())
    pm, p_llm = specialist("project_manager", "**Project Timeline:** ...")
    director_llm = Scripted(script=[
        tool_call("brand_strategist", "Launch EcoFlow"), tool_call("copywriter"), tool_call("designer"),
        tool_call("critic"),
        tool_call("project_manager"),          # the model jumps ahead: must be BLOCKED
        tool_call("designer", "fix focus"), tool_call("critic"), tool_call("project_manager"),
        say("**Campaign: EcoFlow** (status: APPROVED)"),
    ], seen=[])
    director = Agent(name="creative_director", model=director_llm, instruction="x",
                     tools=[AgentTool(agent=a) for a in (strategist, copywriter, designer, critic, pm)],
                     before_tool_callback=o.before_tool, after_tool_callback=o.after_tool)

    async def go():
        runner = InMemoryRunner(agent=director, app_name="t")
        s = await runner.session_service.create_session(app_name="t", user_id="u")
        async for _ in runner.run_async(user_id="u", session_id=s.id, new_message=types.Content(
                role="user", parts=[types.Part(text="Launch EcoFlow")])):
            pass
        return (await runner.session_service.get_session(app_name="t", user_id="u", session_id=s.id)).state

    state = asyncio.run(go())
    c = state[o.STATE_KEY]
    assert c["approved"] and c["failed_reviews"] == 1 and c["plan"].startswith("**Project Timeline:**")
    assert any(line.startswith("blocked project_manager") for line in c["log"])
    # The designer's second (revision) request carried the critic's feedback and the old images.
    assert "CRITIC_FEEDBACK:\n**POSTS REVIEW:**" in d_llm.seen[1] and f"- Visual 1: {U1}" in d_llm.seen[1]
    # The project manager saw the approved campaign, and was called exactly once.
    assert len(p_llm.seen) == 1 and "All Approved: YES" in p_llm.seen[0]
    # The orchestrator model was told what to do after each review.
    assert any("ORCHESTRATOR DECISION: NEEDS_REVISION" in t for t in director_llm.seen)


def test_real_director_wiring():
    import os
    import subprocess
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "GEMINI_MODEL": "m", "STRATEGIST_AGENT_URL": "https://s.run.app/",
           "COPYWRITER_AGENT_URL": "", "DESIGNER_AGENT_URL": "https://d.run.app",
           "CRITIC_AGENT_URL": "https://c.run.app", "PM_AGENT_URL": "https://p.run.app"}
    code = ("import sys; sys.path.insert(0, 'agents');"
            "from creative_director.agent import root_agent as a, root_app as app, agent_card_url;"
            "print([t.name for t in a.tools]);"
            "print(a.before_tool_callback.__name__, a.after_tool_callback.__name__);"
            "print(agent_card_url('https://s.run.app/'), app.events_compaction_config is not None)")
    p = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    tools, callbacks, card = p.stdout.strip().splitlines()[-3:]
    assert tools == "['display_image', 'get_image_links', 'brand_strategist', 'designer', 'critic', 'project_manager']"
    assert callbacks == "before_tool after_tool"
    assert card == "https://s.run.app/.well-known/agent-card.json True"


# ---- Phase 7: failures fail closed ------------------------------------------------------

def test_designer_without_images_cannot_reach_review_or_plan():
    ctx = Ctx()
    call(ctx, "brand_strategist", "brief"); reply(ctx, "brand_strategist", RESEARCH)
    call(ctx, "copywriter"); reply(ctx, "copywriter", CAPTIONS)
    call(ctx, "designer"); reply(ctx, "designer", "Generated: ERROR - quota exceeded")
    assert "no image links yet" in call(ctx, "critic")[1]["result"]
    assert "not APPROVED" in call(ctx, "project_manager")[1]["result"]


def test_specialist_error_becomes_retry_then_stop():
    ctx = Ctx()
    call(ctx, "brand_strategist", "brief")
    first = o.on_tool_error(Tool("brand_strategist"), {}, ctx, TimeoutError("cold start"))
    assert first["result"].startswith("ERROR: the brand_strategist call failed (TimeoutError: cold start)")
    assert "Retry this exact call once." in first["result"]
    second = o.on_tool_error(Tool("brand_strategist"), {}, ctx, ConnectionError("reset"))
    assert "Do not retry it" in second["result"] and "NOT APPROVED" in second["result"]
    assert o.after_tool(Tool("brand_strategist"), {}, ctx, second) is None   # error text is not stored
    assert ctx.state[o.STATE_KEY]["research"] == ""


def test_non_specialist_errors_are_not_swallowed():
    assert o.on_tool_error(Tool("get_image_links"), {}, Ctx(), RuntimeError("x")) is None


def test_full_campaign_survives_a_failing_specialist():
    class Flaky(BaseLlm):
        model: str = "flaky"
        calls: int = 0

        async def generate_content_async(self, llm_request, stream=False):
            self.calls += 1
            if self.calls == 1:
                raise ConnectionError("upstream connect error")
            yield say(RESEARCH)

    flaky = Flaky()
    strategist = Agent(name="brand_strategist", model=flaky, instruction="x")
    director_llm = Scripted(script=[tool_call("brand_strategist", "Launch EcoFlow"),
                                    tool_call("brand_strategist", "Launch EcoFlow"),
                                    say("done")], seen=[])
    director = Agent(name="creative_director", model=director_llm, instruction="x",
                     tools=[AgentTool(agent=strategist)], before_tool_callback=o.before_tool,
                     after_tool_callback=o.after_tool, on_tool_error_callback=o.on_tool_error)

    async def go():
        runner = InMemoryRunner(agent=director, app_name="t")
        s = await runner.session_service.create_session(app_name="t", user_id="u")
        async for _ in runner.run_async(user_id="u", session_id=s.id, new_message=types.Content(
                role="user", parts=[types.Part(text="Launch EcoFlow")])):
            pass
        return (await runner.session_service.get_session(app_name="t", user_id="u", session_id=s.id)).state

    c = asyncio.run(go())[o.STATE_KEY]
    assert c["research"] == RESEARCH                      # the retry succeeded
    assert c["failures"] == {"brand_strategist": 1}
    assert any("Retry this exact call once" in t for t in director_llm.seen)


# ---- Phase 8: what the first deployed run showed ------------------------------------------

def test_empty_results_count_as_failures_even_when_the_brief_is_reworded():
    # Deployed run: the strategist URL was unreachable, RemoteA2aAgent returned "" (no
    # exception), and the model kept re-calling with reworded briefs, 9 times.
    ctx = Ctx()
    assert call(ctx, "brand_strategist", "Launch EcoFlow")[1] is None
    first = o.after_tool(Tool("brand_strategist"), {}, ctx, "")
    assert first["result"].startswith("ERROR: the brand_strategist call failed (empty result")
    assert "Retry this exact call once." in first["result"]
    assert call(ctx, "brand_strategist", "Launch campaign: EcoFlow bottle")[1] is None   # reworded retry
    second = o.after_tool(Tool("brand_strategist"), {}, ctx, "   ")
    assert "Do not retry it" in second["result"]
    third = call(ctx, "brand_strategist", "EcoFlow launch, millennials")[1]
    assert third["result"].startswith("BLOCKED: brand_strategist already failed 2 times")
    c = ctx.state[o.STATE_KEY]
    assert c["failures"] == {"brand_strategist": 2} and c["research"] == ""
    assert sum(x == "called brand_strategist" for x in c["log"]) == 2


def test_new_research_still_starts_a_fresh_campaign():
    ctx = Ctx()
    call(ctx, "brand_strategist", "brief"); o.after_tool(Tool("brand_strategist"), {}, ctx, "")
    call(ctx, "brand_strategist", "brief"); reply(ctx, "brand_strategist", RESEARCH)
    call(ctx, "brand_strategist", "another product")       # a new campaign after real research
    c = ctx.state[o.STATE_KEY]
    assert c["failures"] == {} and c["brief"] == "another product"


def test_counters_read_back_as_floats_are_ints_again():
    ctx = Ctx()
    ctx.state[o.STATE_KEY] = {**o.new_campaign(brief="b"), "failed_reviews": 1.0,
                              "unparseable_reviews": 0.0, "failures": {"copywriter": 1.0}}
    c = o._campaign(ctx.state)
    assert c["failed_reviews"] == 1 and isinstance(c["failed_reviews"], int)
    assert c["failures"] == {"copywriter": 1} and isinstance(c["failures"]["copywriter"], int)
