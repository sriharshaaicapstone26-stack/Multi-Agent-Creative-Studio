"""Multimodal image review tool: Gemini looks at the actual image in GCS.

The image is passed as Part.from_uri(gs://...), so Vertex AI reads it server-side; the
Critic container never downloads it. Gemini is forced to answer in JSON matching
_GeminiReview. The approval status is then derived from the score in code, so a review
can never say "8/10 NEEDS_REVISION" or "4/10 APPROVED".
"""

from __future__ import annotations

import os
from typing import Literal, Optional

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

try:
    from .verdict import APPROVAL_THRESHOLD
except ImportError:
    from verdict import APPROVAL_THRESHOLD

_RETRY = types.HttpRetryOptions(attempts=3, exp_base=2, initial_delay=5,
                                http_status_codes=[429, 500, 503, 504])
_MIME = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "png": "image/png"}

REVIEW_PROMPT = """You are reviewing an AI-generated image for an Instagram campaign.

Campaign context: {context}
Concept name: {concept}

Look at the image itself and evaluate:
- Visual quality and composition (sharpness, artefacts, distorted hands/faces/text)
- Brand alignment and fit for the target audience
- Instagram suitability (scroll-stopping, works at phone size, correct format)
- Alignment with the caption/concept described in the context

Scoring guide:
- 9-10: exceptional, publish as-is
- 7-8:  good, minor polish only
- 5-6:  has potential but needs improvement
- 1-4:  significant issues (including blank, placeholder or off-topic images)

Be specific: name what you see. Suggestions must be concrete changes to the image prompt."""


class _GeminiReview(BaseModel):
    """Schema Gemini must fill (forced JSON)."""
    score: int = Field(ge=1, le=10, description="Quality score from 1 to 10")
    approval_status: Literal["APPROVED", "NEEDS_REVISION"]
    what_works: str = Field(description="Specific visual strengths observed in the image")
    issues: str = Field(description="Specific problems identified, or 'None' if approved")
    suggestions: str = Field(description="Concrete improvements if NEEDS_REVISION, or 'None'")


class ImageReviewResult(BaseModel):
    """What the Critic agent receives from review_image."""
    status: Literal["success", "error"]
    concept_name: str
    gcs_uri: str
    score: Optional[int] = None
    approval_status: Optional[Literal["APPROVED", "NEEDS_REVISION"]] = None
    what_works: Optional[str] = None
    issues: Optional[str] = None
    suggestions: Optional[str] = None
    error: Optional[str] = None


def mime_for(gcs_uri: str) -> str:
    ext = gcs_uri.rsplit(".", 1)[-1].lower() if "." in gcs_uri.rsplit("/", 1)[-1] else ""
    return _MIME.get(ext, "image/png")


def status_for(score: int) -> str:
    return "APPROVED" if score >= APPROVAL_THRESHOLD else "NEEDS_REVISION"


def _call_gemini(gcs_uri: str, prompt: str) -> _GeminiReview:
    project = os.environ.get("GOOGLE_CLOUD_PROJECT", "").strip()
    model = os.environ.get("GEMINI_MODEL", "").strip()
    if not project or not model:
        raise RuntimeError("GOOGLE_CLOUD_PROJECT and GEMINI_MODEL must be set")
    client = genai.Client(vertexai=True, project=project,
                          location=os.environ.get("GOOGLE_CLOUD_LOCATION", "global"))
    response = client.models.generate_content(
        model=model,
        contents=[types.Part.from_uri(file_uri=gcs_uri, mime_type=mime_for(gcs_uri)), prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=_GeminiReview,
            temperature=0.2,
            # Thinking tokens count against this cap; leave headroom (see CAPSTONE.md).
            max_output_tokens=4096,
            http_options=types.HttpOptions(retry_options=_RETRY, timeout=120_000),
        ),
    )
    if not response.text:
        reason = response.candidates[0].finish_reason if response.candidates else "no candidates"
        raise RuntimeError(f"empty review from Gemini (finish_reason={reason})")
    return _GeminiReview.model_validate_json(response.text)


def review_image(gcs_uri: str, concept_name: str, campaign_context: str) -> dict:
    """
    Review one campaign image stored in Cloud Storage by actually looking at it.

    Args:
        gcs_uri: The image's Cloud Storage URI exactly as the Designer returned it (gs://...).
        concept_name: The visual's label, e.g. "Visual 1" or "caption1_morning-streak".
        campaign_context: The brief, target audience and the caption this image illustrates.

    Returns:
        {"status": "success", "concept_name", "gcs_uri", "score" (1-10),
         "approval_status" ("APPROVED" if score >= 7 else "NEEDS_REVISION"),
         "what_works", "issues", "suggestions"} or {"status": "error", "error": ...}.
    """
    if not gcs_uri.startswith("gs://"):
        return ImageReviewResult(status="error", concept_name=concept_name, gcs_uri=gcs_uri,
                                 error="gcs_uri must start with gs://").model_dump(exclude_none=True)
    prompt = REVIEW_PROMPT.format(context=campaign_context.strip() or "(none given)",
                                  concept=concept_name)
    try:
        review = _call_gemini(gcs_uri, prompt)
    except Exception as e:  # after SDK retries: report, never crash the Critic
        return ImageReviewResult(status="error", concept_name=concept_name, gcs_uri=gcs_uri,
                                 error=f"{type(e).__name__}: {e}").model_dump(exclude_none=True)
    data = review.model_dump()
    data["approval_status"] = status_for(review.score)  # score decides, not the model's label
    return ImageReviewResult(status="success", concept_name=concept_name, gcs_uri=gcs_uri,
                             **data).model_dump(exclude_none=True)
