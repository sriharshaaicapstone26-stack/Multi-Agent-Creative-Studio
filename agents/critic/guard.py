"""Deterministic guard around the Critic's verdict.

The Critic model does the judging (it reads the copy and calls review_image per image).
Code does the bookkeeping, so the verdict the orchestrator parses is always well-formed
and consistent with the actual image reviews:

1. before_agent: record every gs:// URI in the incoming message (the images to review).
2. after_tool:   record each review_image result.
3. after_model:  on the final answer, review any image the model skipped, then rebuild the
                 VISUALS section from the recorded results (lowest score wins, any
                 NEEDS_REVISION fails it, no images -> NOT_REVIEWED), make POSTS status agree
                 with its score, and compute All Approved / Overall Score.

State lives under a temp: key tagged with the invocation id, so reviews from an earlier
revision round can never leak into a later verdict.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any, Callable, Optional

from google.genai import types

try:
    from .image_review_tool import review_image
    from .verdict import (NEEDS_REVISION, NOT_REVIEWED, APPROVED, Section, enforce_status,
                          has_unsupported_claims, parse_verdict, render_verdict, status_from_reviews)
except ImportError:
    from image_review_tool import review_image
    from verdict import (NEEDS_REVISION, NOT_REVIEWED, APPROVED, Section, enforce_status,
                         has_unsupported_claims, parse_verdict, render_verdict, status_from_reviews)

STATE_KEY = "temp:critic_guard"
_GS_URI = re.compile(r"gs://[A-Za-z0-9._-]+/[^\s'\"<>)\]]+")
_MAX_CONTEXT = 2000

# Replaced in tests.
REVIEW_FN: Callable[[str, str, str], dict] = review_image


def find_gcs_uris(text: str) -> list[str]:
    seen, out = set(), []
    for uri in _GS_URI.findall(text or ""):
        uri = uri.rstrip(".,;:*`")
        if uri not in seen:
            seen.add(uri)
            out.append(uri)
    return out


def _visual_number(concept: str, uri: str, index: int) -> int:
    for source in (concept or "", uri.rsplit("/", 1)[-1]):
        m = re.search(r"(?:caption|visual)[\s_-]*(\d+)", source, re.IGNORECASE)
        if m:
            return int(m.group(1))
    return index + 1


def _text_of(content: Optional[types.Content]) -> str:
    if not content or not content.parts:
        return ""
    return "\n".join(p.text for p in content.parts if p.text and not getattr(p, "thought", False))


# ---- pure: build the VISUALS section from review results -----------------------------

def visuals_from_reviews(expected: list[str], reviews: dict[str, dict]) -> tuple[Section, str]:
    """(section, per_image_text). Ordered by the expected URIs, then any extra reviews."""
    uris = list(expected) + [u for u in reviews if u not in expected]
    if not uris:
        return Section(score=None, status=NOT_REVIEWED, fields={
            "what works": "No images provided for review.", "issues": "None", "suggestions": "None"}), ""
    rows, works, issues, suggestions, scores = [], [], [], [], []
    failed = False
    for i, uri in enumerate(uris):
        r = reviews.get(uri) or {"status": "error", "error": "not reviewed"}
        label = f"Visual {_visual_number(r.get('concept_name', ''), uri, i)}"
        if r.get("status") != "success" or r.get("score") is None:
            failed = True
            rows.append(f"{label} = review failed")
            issues.append(f"{label}: image could not be reviewed ({r.get('error', 'unknown error')})")
            continue
        score = int(r["score"])
        status = status_from_reviews([score])
        scores.append(score)
        rows.append(f"{label} = {score}/10 {status}")
        if r.get("what_works"):
            works.append(f"{label}: {r['what_works']}")
        if status != APPROVED:
            failed = True
            issues.append(f"{label}: {r.get('issues') or 'below threshold'}")
            suggestions.append(f"{label}: {r.get('suggestions') or 'regenerate with a stronger prompt'}")
    section = Section(
        score=min(scores) if scores else None,
        status=NEEDS_REVISION if failed or not scores else APPROVED,
        fields={"what works": " | ".join(works) or "None",
                "issues": " | ".join(issues) or "None",
                "suggestions": " | ".join(suggestions) or "None"},
    )
    return section, "; ".join(rows)


def normalize_verdict(model_text: str, expected: list[str], reviews: dict[str, dict]) -> str:
    parsed = parse_verdict(model_text)
    if parsed.posts is not None and parsed.posts.score is not None and parsed.posts.status:
        posts = enforce_status(parsed.posts)
        if has_unsupported_claims(posts):
            # Invented product facts are a hard fail, whatever score the model gave.
            claims = posts.fields["unsupported claims"]
            posts.status = NEEDS_REVISION
            posts.score = min(posts.score, 6)
            issues = posts.fields.get("issues", "")
            posts.fields["issues"] = f"Unsupported claims: {claims}" + (
                f" | {issues}" if issues and issues.lower() != "none" else "")
            if not posts.fields.get("suggestions") or posts.fields["suggestions"].lower() == "none":
                posts.fields["suggestions"] = "Remove or rephrase every unsupported claim."
    else:
        posts = Section(score=None, status=NEEDS_REVISION, fields={
            "what works": "None",
            "issues": "The Critic did not return a readable posts review.",
            "suggestions": "Re-run the Critic."})
    visuals, per_image = visuals_from_reviews(expected, reviews)
    priority = parsed.priority if parsed.priority and parsed.priority.lower() != "none" else ""
    if not priority:
        weakest = [s for s in (posts, visuals) if s.status == NEEDS_REVISION]
        if weakest:
            priority = weakest[0].fields.get("suggestions") or weakest[0].fields.get("issues") or ""
    return render_verdict(posts, visuals, priority, per_image)


# ---- ADK callbacks --------------------------------------------------------------------

def _guard_state(ctx) -> dict[str, Any]:
    st = ctx.state.get(STATE_KEY)
    if not st or st.get("invocation_id") != ctx.invocation_id:
        st = {"invocation_id": ctx.invocation_id, "expected": [], "context": "", "reviews": {}}
    return st


def before_agent(callback_context) -> None:
    text = _text_of(callback_context.user_content)
    st = {"invocation_id": callback_context.invocation_id, "expected": find_gcs_uris(text),
          "context": text[:_MAX_CONTEXT], "reviews": {}}
    callback_context.state[STATE_KEY] = st
    return None


def after_tool(tool, args: dict, tool_context, tool_response: dict) -> Optional[dict]:
    if getattr(tool, "name", "") != "review_image":
        return None
    result = tool_response.get("result", tool_response) if isinstance(tool_response, dict) else {}
    if hasattr(result, "model_dump"):
        result = result.model_dump(exclude_none=True)
    uri = (result or {}).get("gcs_uri") or args.get("gcs_uri")
    if uri:
        st = _guard_state(tool_context)
        st["reviews"] = {**st["reviews"], uri: dict(result)}
        tool_context.state[STATE_KEY] = st  # reassign so ADK records the change
    return None


async def after_model(callback_context, llm_response):
    if getattr(llm_response, "partial", False) or not llm_response.content:
        return None
    parts = llm_response.content.parts or []
    if any(p.function_call for p in parts):
        return None  # mid-turn tool call, not the final verdict
    st = _guard_state(callback_context)
    reviews = dict(st["reviews"])
    for uri in st["expected"]:
        if uri not in reviews:  # the model skipped this image: review it ourselves
            concept = uri.rsplit("/", 1)[-1]
            reviews[uri] = await asyncio.to_thread(REVIEW_FN, uri, concept, st["context"])
    st["reviews"] = reviews
    callback_context.state[STATE_KEY] = st
    text = normalize_verdict(_text_of(llm_response.content), st["expected"], reviews)
    return llm_response.model_copy(update={
        "content": types.Content(role="model", parts=[types.Part(text=text)])})
