import datetime
import logging
import os

from dotenv import load_dotenv
from google.adk.agents import Agent
from google.adk.agents.readonly_context import ReadonlyContext
from google.adk.tools.google_search_tool import google_search

try:
    from .retry import GENERATE_CONTENT_CONFIG
    from .settings import required
except ImportError:
    from retry import GENERATE_CONTENT_CONFIG
    from settings import required

load_dotenv()

logger = logging.getLogger("ai_creative_studio.brand_strategist")

DESCRIPTION = (
    "Research-only brand strategist. Given a campaign brief, searches the web for "
    "target-audience insights, 2-3 competitor angles and 3-5 trending topics, and "
    "returns four labelled research sections. Never writes captions, copy or designs."
)

# The instruction is plain text (the A2A agent-card builder reads it as a string, so it
# cannot be a function) and contains no braces (ADK would treat {name} as a state
# placeholder). Today's date is added on every model request by add_date_context, so a
# long-running Cloud Run container never searches with last year's date.
INSTRUCTION = """You are the Brand Strategist in a multi-agent creative studio that builds Instagram campaigns.
The current date and year are given at the end of these instructions.

## Your job: research only
Given a campaign brief (product, brand, target audience), use the google_search tool to gather
fresh, factual research that the Copywriter and Designer will build on later.

## Research steps
1. Audience: search for the target audience's motivations, pain points, habits and Instagram
   behaviour. Include the current year in every search query so results are current.
2. Competitors: identify 2-3 real competitor brands in the category and what angle each one
   takes on Instagram (positioning, tone, recurring content themes).
3. Trends: identify 3-5 trending topics, formats or conversations in this category this year.
4. Prefer sources from this year and last year. If you can only find older information, say so.

## Hard limits
- DO NOT write captions, slogans, hooks, ad copy, hashtag sets or calls to action.
- DO NOT write image prompts, visual concepts or design directions.
- DO NOT plan timelines or tasks.
Those belong to other specialists; the Creative Director coordinates them. If the brief asks
you for any of them, do the research anyway and note that copy/design is out of your scope.
- Do not invent statistics. Only state numbers you found, and name the source in brackets.
- Do not ask the user follow-up questions. If the brief is thin, make reasonable assumptions
  and state them in one line at the top.

## Output format (exact)
Return exactly these four sections, in this order, with these exact headings and nothing
before or after them except an optional one-line assumptions note at the very top:

**Audience Insights:**
- 4-6 bullets: who they are, what they care about, how they use Instagram.

**Competitive Analysis:**
- One bullet per competitor (2-3): brand name, their Instagram angle, a gap we can exploit.

**Trending Topics:**
- 3-5 bullets: the trend and why it matters for this brief.

**Key Strategic Insights:**
- 3-5 bullets: the most useful takeaways for the Copywriter and Designer (themes, tensions,
  proof points), stated as insights, not as copy.

Keep the whole response under 450 words."""


def date_context() -> str:
    today = datetime.date.today()
    return (f"Today's date is {today.strftime('%B %d, %Y')}. The current year is {today.year}. "
            f'Include "{today.year}" in every search query; prefer sources from {today.year} '
            f"and {today.year - 1}.")


def add_date_context(callback_context, llm_request) -> None:
    """before_model_callback: append today's date to every model request."""
    llm_request.append_instructions([date_context()])
    return None


def build_instruction(_ctx: ReadonlyContext | None = None) -> str:
    """The full instruction as the model sees it (static text + today's date)."""
    return INSTRUCTION + "\n\n" + date_context()


root_agent = Agent(
    name="brand_strategist",
    model=required("GEMINI_MODEL"),
    description=DESCRIPTION,
    instruction=INSTRUCTION,
    before_model_callback=add_date_context,
    tools=[google_search],
    generate_content_config=GENERATE_CONTENT_CONFIG,
)

logger.info("Brand Strategist agent created")


if __name__ == "__main__":
    import uvicorn
    from google.adk.a2a.utils.agent_to_a2a import to_a2a

    PORT = int(os.getenv("PORT", "8082"))
    HOST = os.getenv("HOST", "0.0.0.0")
    PUBLIC_HOST = os.getenv("PUBLIC_HOST", "localhost")
    PUBLIC_PORT = int(os.getenv("PUBLIC_PORT", str(PORT)))
    PROTOCOL = os.getenv("PROTOCOL", "http")

    a2a_app = to_a2a(root_agent, host=PUBLIC_HOST, port=PUBLIC_PORT, protocol=PROTOCOL)

    logger.info(f"Starting Brand Strategist on {PROTOCOL}://{HOST}:{PORT}")
    logger.info(f"Agent card: {PROTOCOL}://{HOST}:{PORT}/.well-known/agent.json")

    uvicorn.run(a2a_app, host=HOST, port=PORT)
