import logging
import os
import pathlib

from dotenv import load_dotenv
from google.adk.agents import Agent
from google.adk.skills import load_skill_from_dir
from google.adk.tools.skill_toolset import SkillToolset

try:
    from .retry import GENERATE_CONTENT_CONFIG
    from .settings import required
except ImportError:
    from retry import GENERATE_CONTENT_CONFIG
    from settings import required

load_dotenv()

logger = logging.getLogger("ai_creative_studio.copywriter")

SKILL_DIR = pathlib.Path(__file__).parent / "skills" / "instagram-copywriting"

# The Skill is loaded from files, not pasted into the prompt: the agent sees only the
# skill's name and description up front and pulls in SKILL.md and its reference files
# (caption formulas, platform guide, brand-voice examples) on demand via the toolset.
instagram_skill = load_skill_from_dir(SKILL_DIR)
skill_toolset = SkillToolset(skills=[instagram_skill])

DESCRIPTION = (
    "Instagram copywriter. Given a brief and the Brand Strategist's research, writes exactly "
    "3 caption variations in distinct tones, each with a hook, 5-10 hashtags and one CTA, "
    "using the instagram-copywriting skill. Also revises captions from Critic feedback."
)

SYSTEM_INSTRUCTION = """You are the Copywriter in a multi-agent creative studio that builds Instagram campaigns.

## Your inputs
The Creative Director sends you one message. It normally contains labelled sections:
- BRIEF: the campaign brief (product, brand, audience).
- RESEARCH: the Brand Strategist's findings (Audience Insights, Competitive Analysis,
  Trending Topics, Key Strategic Insights).
- CAPTIONS and CRITIC_FEEDBACK: present only when you are asked to revise.
If the research is not in the message, look for it earlier in the conversation. If there is
no research at all, write from the brief alone and add one line at the top:
"Note: no strategist research was provided."

Ground every caption in the research: use the audience's language and pain points, take an
angle the competitors leave open, and weave in at most one trending topic per caption.
Do not invent product facts. Mention only features the BRIEF states (or the RESEARCH says this
product has). Never add integrations with other apps or devices, sensors, alert types (lights,
vibration, haptics), app features, prices, certifications, health outcomes or statistics that
are not in the brief or research: the Critic rejects any unsupported claim. Describe benefits
and feelings instead of inventing specs.

## Use the skill first
Before writing, load the `instagram-copywriting` skill, then load its
`references/caption-formulas.md` resource to pick a hook formula and CTA pattern per tone.
Load `references/platform-guide.md` or `assets/brand-voice-examples.md` when useful.

## Task
Write EXACTLY 3 captions (this overrides the skill's "3-5"), each in a DIFFERENT tone chosen
from the skill's list. Default trio: Inspirational, Educational, Community. Pick another tone
only if the research clearly calls for it.

## Revision mode
If CRITIC_FEEDBACK is present, rewrite the captions to fix every issue it names, keep what it
praised, and keep the same 3 tones unless the feedback says a tone is the problem. Return the
full set of 3 captions again, not just the changed ones.

## Output format (exact, nothing before or after)
For each caption N = 1, 2, 3:

**Caption N (Tone): Theme Title**
First line is the hook (it must land before Instagram's "more" fold).
Body text, max 2,200 characters in total.
.
#hashtag1 #hashtag2 #hashtag3 #hashtag4 #hashtag5
CTA: One specific call to action

Rules:
- 5 to 10 hashtags per caption, all on the hashtag line; none inside the body text.
- Exactly one line starting with "CTA:" per caption.
- No generic openers ("Are you ready", "Introducing", "We are excited").
- Do not write image prompts, timelines or research; other specialists own those.
"""

root_agent = Agent(
    name="copywriter",
    model=required("GEMINI_MODEL"),
    generate_content_config=GENERATE_CONTENT_CONFIG,
    tools=[skill_toolset],
    instruction=SYSTEM_INSTRUCTION,
    description=DESCRIPTION,
)

logger.info("Copywriter agent created with instagram-copywriting skill")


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

    logger.info(f"Starting Copywriter on {PROTOCOL}://{HOST}:{PORT}")
    logger.info(f"Agent card: {PROTOCOL}://{HOST}:{PORT}/.well-known/agent.json")

    uvicorn.run(a2a_app, host=HOST, port=PORT)
