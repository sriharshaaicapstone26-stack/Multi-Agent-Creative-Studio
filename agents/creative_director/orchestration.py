"""Code-enforced orchestration around the Creative Director's LLM.

The LLM decides the conversation; this module guarantees the pipeline rules, through two
ADK callbacks on the orchestrator:

before_tool (runs before every specialist call)
  * Context envelope: replaces the LLM's `request` with labelled sections built from what
    earlier specialists actually returned (BRIEF / RESEARCH / CAPTIONS / IMAGES /
    CRITIC_FEEDBACK), followed by the LLM's own instructions. Nothing depends on the LLM
    copying long outputs correctly, and event compaction cannot drop them.
  * Order gates: copywriter needs research, designer needs captions, critic needs images
    (or a designer attempt), project_manager needs an APPROVED verdict.
  * Revision rules: only the specialist the Critic flagged may be re-run, at most
    MAX_REVISION_ROUNDS times; after that the campaign is returned NOT APPROVED and the
    Project Manager is never called.

after_tool (runs after every specialist call)
  * Stores each output in session state.
  * Parses the Critic's verdict with verdict.py (fail-closed) and appends an
    "ORCHESTRATOR DECISION" line that tells the LLM exactly what to do next.

A blocked call returns {"result": "BLOCKED: ..."} without contacting the specialist.
"""

from __future__ import annotations

import re
from typing import Any, Optional

try:
    from .verdict import decide, parse_verdict
except ImportError:
    from verdict import decide, parse_verdict

STATE_KEY = "campaign"
MAX_REVISION_ROUNDS = 2
SPECIALISTS = ("brand_strategist", "copywriter", "designer", "critic", "project_manager")
_GS_URI = re.compile(r"gs://[A-Za-z0-9._-]+/[^\s'\"<>)\]]+")


def new_campaign(brief: str = "") -> dict[str, Any]:
    return {
        "brief": brief, "research": "", "captions": "", "designs": "", "images": [],
        "critic": "", "verdict": None, "approved": False, "failed_reviews": 0,
        "unparseable_reviews": 0, "designer_attempted": False, "plan": "", "log": [], "failures": {},
    }


def find_gcs_uris(text: str) -> list[str]:
    out: list[str] = []
    for uri in _GS_URI.findall(text or ""):
        uri = uri.rstrip(".,;:*`")
        if uri not in out:
            out.append(uri)
    return out


def envelope(**sections: str) -> str:
    return "\n\n".join(f"{name.upper()}:\n{body.strip()}" for name, body in sections.items() if body and body.strip())


def _images_section(c: dict) -> str:
    return "\n".join(f"- Visual {i + 1}: {u}" for i, u in enumerate(c["images"]))


def revision_mode(c: dict) -> bool:
    return c["verdict"] is not None and not c["approved"]


def gate(tool_name: str, c: dict) -> Optional[str]:
    """Why this call must not happen now, or None if it may."""
    v = c["verdict"] or {}
    over_cap = c["failed_reviews"] > MAX_REVISION_ROUNDS
    if tool_name in ("copywriter", "designer") and revision_mode(c) and not v.get("parsed") and not over_cap:
        return "the last Critic verdict was unreadable; call critic again before revising anything."
    if tool_name == "copywriter":
        if not c["research"]:
            return "call brand_strategist first; the Copywriter needs research."
        if revision_mode(c):
            if over_cap:
                return (f"revision cap reached ({MAX_REVISION_ROUNDS} rounds). Do not revise again: deliver "
                        "the campaign as NOT APPROVED and do not call project_manager.")
            if v.get("parsed") and not v.get("revise_posts"):
                return "the Critic approved the posts; only the visuals need revision (call designer)."
    if tool_name == "designer":
        if not c["captions"]:
            return "call copywriter first; the Designer needs captions."
        if revision_mode(c):
            if over_cap:
                return (f"revision cap reached ({MAX_REVISION_ROUNDS} rounds). Do not revise again: deliver "
                        "the campaign as NOT APPROVED and do not call project_manager.")
            if v.get("parsed") and not v.get("revise_visuals"):
                return "the Critic approved the visuals; only the posts need revision (call copywriter)."
    if tool_name == "critic":
        if not c["captions"]:
            return "call copywriter first; there is nothing to review."
        if not c["images"]:
            # Require real image links, not just a designer attempt: a review without images
            # would mark visuals NOT_REVIEWED (= approved) and let an image-less campaign through.
            return ("call designer first; the Critic must review the actual images, and there are "
                    "no image links yet.")
        if over_cap and not c["approved"]:
            return "revision cap reached; deliver the campaign as NOT APPROVED."
    if tool_name == "project_manager" and not c["approved"]:
        return ("the campaign is not APPROVED by the Critic. Only an approved campaign may be planned. "
                "Follow the last ORCHESTRATOR DECISION.")
    return None


def build_request(tool_name: str, llm_request: str, c: dict) -> str:
    """The message the specialist actually receives."""
    note = f"INSTRUCTIONS FROM CREATIVE DIRECTOR:\n{llm_request.strip()}" if llm_request.strip() else ""
    feedback = c["critic"] if revision_mode(c) else ""
    if tool_name == "brand_strategist":
        return llm_request
    if tool_name == "copywriter":
        return envelope(brief=c["brief"], research=c["research"],
                        captions=c["captions"] if feedback else "", critic_feedback=feedback) + "\n\n" + note
    if tool_name == "designer":
        return envelope(brief=c["brief"], research=c["research"], captions=c["captions"],
                        images=_images_section(c) if feedback else "", critic_feedback=feedback) + "\n\n" + note
    if tool_name == "critic":
        return envelope(brief=c["brief"], research=c["research"], captions=c["captions"],
                        images=_images_section(c), designer_output=c["designs"]) + "\n\n" + note
    if tool_name == "project_manager":
        return envelope(brief=c["brief"], captions=c["captions"], images=_images_section(c),
                        critic_feedback=c["critic"]) + "\n\n" + note
    return llm_request


def next_step(c: dict) -> str:
    """The ORCHESTRATOR DECISION appended to the Critic's result."""
    v = c["verdict"]
    if c["approved"]:
        return "APPROVED. Next: call project_manager to plan the approved campaign."
    if not v["parsed"]:
        if c["failed_reviews"] > MAX_REVISION_ROUNDS:
            return ("Critic verdict unreadable and the revision cap is reached. Deliver the campaign as "
                    "NOT APPROVED; do not call project_manager.")
        return "Critic verdict unreadable (treated as NOT approved). Next: call critic again with the same material."
    if c["failed_reviews"] > MAX_REVISION_ROUNDS:
        return (f"NEEDS_REVISION after {MAX_REVISION_ROUNDS} revision rounds: cap reached. Deliver research, "
                "captions, images and this review as NOT APPROVED. Do not call project_manager.")
    targets = [n for n, flag in (("copywriter", v["revise_posts"]), ("designer", v["revise_visuals"])) if flag]
    round_no = c["failed_reviews"]
    return (f"NEEDS_REVISION ({v['reason']}). Revision round {round_no} of {MAX_REVISION_ROUNDS}. Next: call "
            + " then ".join(targets) + " (the Critic's feedback is attached automatically), then call critic again.")


# ---- ADK callbacks --------------------------------------------------------------------

COUNTERS = ("failed_reviews", "unparseable_reviews")


def _campaign(state) -> dict:
    c = dict(state.get(STATE_KEY) or new_campaign())
    # Agent Engine's session store returns JSON numbers as floats (1 -> 1.0).
    for key in COUNTERS:
        c[key] = int(c.get(key) or 0)
    c["failures"] = {k: int(v) for k, v in (c.get("failures") or {}).items()}
    return c


def before_tool(tool, args: dict, tool_context) -> Optional[dict]:
    name = getattr(tool, "name", "")
    if name not in SPECIALISTS:
        return None
    c = _campaign(tool_context.state)
    llm_request = str(args.get("request", ""))
    if name == "brand_strategist" and (c["research"] or c["brief"] != llm_request):
        # Research starts a new campaign. Before any research exists, a strategist call is a
        # retry (the model may reword the brief): keep the failure count and the log, so a
        # broken strategist cannot be retried forever.
        carry = {} if c["research"] else {"failures": c["failures"], "log": c["log"]}
        c = {**new_campaign(brief=llm_request), **carry}
    reason = gate(name, c)
    if not reason and c["failures"].get(name, 0) >= MAX_ATTEMPTS_PER_SPECIALIST:
        reason = (f"{name} already failed {c['failures'][name]} times. Do not call it again; deliver "
                  "what you have, marked NOT APPROVED, and say which step failed.")
    if reason:
        c["log"] = c["log"] + [f"blocked {name}: {reason}"]
        tool_context.state[STATE_KEY] = c
        return {"result": f"BLOCKED: {reason}"}
    if name == "designer":
        c["designer_attempted"] = True
    args["request"] = build_request(name, llm_request, c)  # AgentTool sends args["request"]
    c["log"] = c["log"] + [f"called {name}"]
    tool_context.state[STATE_KEY] = c
    return None


def _text(tool_response: Any) -> str:
    if isinstance(tool_response, dict):
        return str(tool_response.get("result", ""))
    return "" if tool_response is None else str(tool_response)


def after_tool(tool, args: dict, tool_context, tool_response: Any) -> Optional[dict]:
    name = getattr(tool, "name", "")
    if name not in SPECIALISTS:
        return None
    text = _text(tool_response)
    if text.startswith(("BLOCKED:", "ERROR:")):
        return None
    c = _campaign(tool_context.state)
    if not text.strip():
        # An unreachable or crashed remote agent does not raise: RemoteA2aAgent yields an
        # error event with no content and AgentTool returns "". Count it as a failure.
        return _failure(name, c, tool_context, "empty result (remote agent unreachable or failed)")
    if name == "brand_strategist":
        c["research"] = text
    elif name == "copywriter":
        c["captions"] = text
    elif name == "designer":
        c["designs"] = text
        uris = find_gcs_uris(text)
        if uris:  # the Designer always returns the full list (unrevised visuals keep their URIs)
            c["images"] = uris
    elif name == "critic":
        c["critic"] = text
        d = decide(parse_verdict(text))
        parsed = not d.reason.startswith("verdict unparseable")
        c["verdict"] = {"parsed": parsed, "approved": d.approved, "revise_posts": d.revise_posts,
                        "revise_visuals": d.revise_visuals, "reason": d.reason}
        c["approved"] = d.approved
        if not d.approved:
            c["failed_reviews"] += 1
            if not parsed:
                c["unparseable_reviews"] += 1
        decision = next_step(c)
        c["log"] = c["log"] + [f"critic: {decision}"]
        tool_context.state[STATE_KEY] = c
        return {"result": f"{text}\n\nORCHESTRATOR DECISION: {decision}"}
    elif name == "project_manager":
        c["plan"] = text
    tool_context.state[STATE_KEY] = c
    return None


MAX_ATTEMPTS_PER_SPECIALIST = 2


def on_tool_error(tool, args: dict, tool_context, error: Exception) -> Optional[dict]:
    """on_tool_error_callback: a failed specialist call (network, timeout, cold start,
    remote crash) becomes an instruction instead of ending the whole campaign run."""
    name = getattr(tool, "name", "")
    if name not in SPECIALISTS:
        return None  # let other tool errors surface as usual
    return _failure(name, _campaign(tool_context.state), tool_context,
                    f"{type(error).__name__}: {str(error)[:200]}")


def _failure(name: str, c: dict, tool_context, detail: str) -> dict:
    failures = dict(c.get("failures", {}))
    failures[name] = failures.get(name, 0) + 1
    c["failures"] = failures
    if failures[name] < MAX_ATTEMPTS_PER_SPECIALIST:
        advice = "Retry this exact call once."
    else:
        advice = (f"{name} has now failed {failures[name]} times. Do not retry it. Tell the user which "
                  "step failed and deliver everything produced so far, marked NOT APPROVED.")
    c["log"] = c["log"] + [f"error {name}: {detail}"]
    tool_context.state[STATE_KEY] = c
    return {"result": f"ERROR: the {name} call failed ({detail}). {advice}"}
