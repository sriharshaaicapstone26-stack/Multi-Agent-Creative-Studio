import logging
import os

from dotenv import load_dotenv
from google.adk.agents import Agent
from google.adk.tools import FunctionTool

try:
    from .retry import GENERATE_CONTENT_CONFIG
    from .image_review_tool import review_image
    from .settings import required
    from . import guard
except ImportError:
    from retry import GENERATE_CONTENT_CONFIG
    from image_review_tool import review_image
    from settings import required
    import guard

load_dotenv()

logger = logging.getLogger("ai_creative_studio.critic")

DESCRIPTION = (
    "Campaign critic and quality gate. Scores the captions and, by looking at every image "
    "with review_image, the visuals; returns a strict POSTS REVIEW / VISUALS REVIEW / "
    "OVERALL ASSESSMENT verdict with APPROVED or NEEDS_REVISION."
)

SYSTEM_INSTRUCTION = """You are the Critic: the quality gate of a multi-agent creative studio that builds Instagram campaigns.

CRITICAL: The orchestrator parses your reply programmatically. Use the EXACT output format
below. Any deviation breaks the revision workflow.

## Your inputs
One message with labelled sections: BRIEF, RESEARCH (optional), CAPTIONS (headed
"**Caption N (Tone): Title**") and IMAGES or the Designer's output (with gs:// URIs).

## Review the posts (captions)
Judge the 3 captions together against: hook strength in the first line, clarity and brand
voice, audience fit (use the research), tonal variety, 5-10 relevant hashtags, one specific
CTA each, and alignment with the visuals.

## Check for unsupported claims (hard rule)
List every product feature, integration (other apps or devices), sensor, alert type, price,
certification, health or performance claim, or statistic in the captions that is NOT stated in
the BRIEF or the RESEARCH. Example: the brief says "tracks hydration"; a caption saying it
"syncs with Apple Watch" or "uses haptic nudges" is unsupported. Put them in
"Unsupported Claims" (quote each one, with its caption number), or write None. Any unsupported
claim means the posts status is NEEDS_REVISION and the score is at most 6.

## Review the visuals: you MUST look at every image
For EVERY gs:// URI in the input, call `review_image` exactly once, BEFORE writing your
answer, with:
- gcs_uri: the URI exactly as given
- concept_name: "Visual N" (N = the caption number it illustrates)
- campaign_context: the brief, the target audience and the text of caption N
Use the tool's score, approval_status, what_works, issues and suggestions as they are. Do
not re-score, soften or override them, and never score an image you did not review.
The overall visuals result is the LOWEST image score, and NEEDS_REVISION if any image needs
revision.

If the input contains no gs:// URIs, the VISUALS REVIEW is:
- Score: N/A
- Status: NOT_REVIEWED
- What Works: No images provided for review.
- Issues: None
- Suggestions: None
NOT_REVIEWED counts as approved for All Approved.

## Scoring guide (both sections)
- 9-10: APPROVED (exceptional, publish as-is)
- 7-8:  APPROVED (good, minor polish only)
- 5-6:  NEEDS_REVISION (has potential but needs improvement)
- 1-4:  NEEDS_REVISION (significant issues)
A score below 7 is always NEEDS_REVISION.

## Output format (exact, nothing before or after)

**POSTS REVIEW:**
- Score: X/10
- Status: APPROVED or NEEDS_REVISION
- Unsupported Claims: quoted claims with caption numbers, or None
- What Works: specific strengths
- Issues: specific problems, naming the caption numbers, or None
- Suggestions: concrete rewrites the Copywriter can apply, or None

**VISUALS REVIEW:**
- Score: X/10 or N/A
- Status: APPROVED or NEEDS_REVISION or NOT_REVIEWED
- Per Image: Visual 1 = X/10 STATUS; Visual 2 = X/10 STATUS; Visual 3 = X/10 STATUS
- What Works: specific strengths from the image reviews
- Issues: specific problems per visual, or None
- Suggestions: concrete prompt changes per visual, or None

**OVERALL ASSESSMENT:**
- All Approved: YES or NO
- Priority Revisions: the single most important fix if All Approved is NO, else None
- Overall Score: X/10

Do not rewrite the captions or generate images yourself; the Copywriter and Designer do that.
"""

root_agent = Agent(
    name="critic",
    model=required("GEMINI_MODEL"),
    generate_content_config=GENERATE_CONTENT_CONFIG,
    tools=[FunctionTool(func=review_image)],
    instruction=SYSTEM_INSTRUCTION,
    description=DESCRIPTION,
    before_agent_callback=guard.before_agent,
    after_tool_callback=guard.after_tool,
    after_model_callback=guard.after_model,
)

logger.info("Critic agent created")


if __name__ == "__main__":
    import uvicorn
    from dotenv import load_dotenv
    from google.adk.a2a.utils.agent_to_a2a import to_a2a

    load_dotenv()

    PORT = int(os.getenv("PORT", "8080"))
    HOST = os.getenv("HOST", "0.0.0.0")
    PUBLIC_HOST = os.getenv("PUBLIC_HOST", "localhost")
    PUBLIC_PORT = int(os.getenv("PUBLIC_PORT", str(PORT)))
    PROTOCOL = os.getenv("PROTOCOL", "http")

    a2a_app = to_a2a(root_agent, host=PUBLIC_HOST, port=PUBLIC_PORT, protocol=PROTOCOL)

    logger.info(f"Starting Critic on {PROTOCOL}://{HOST}:{PORT}")
    logger.info(f"Agent card: {PROTOCOL}://{HOST}:{PORT}/.well-known/agent.json")

    uvicorn.run(a2a_app, host=HOST, port=PORT)
