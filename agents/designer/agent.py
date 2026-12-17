import logging
import os

from dotenv import load_dotenv
from google.adk.agents import Agent
from google.adk.tools import FunctionTool

try:
    from .retry import GENERATE_CONTENT_CONFIG
    from .image_gen_tool import generate_image
    from .settings import required
except ImportError:
    from retry import GENERATE_CONTENT_CONFIG
    from image_gen_tool import generate_image
    from settings import required

load_dotenv()

logger = logging.getLogger("ai_creative_studio.designer")

DESCRIPTION = (
    "Instagram visual designer. For each caption, writes one visual concept and calls "
    "generate_image to create a real image stored in Cloud Storage, returning its gcs_uri. "
    "Also regenerates visuals from Critic feedback."
)

SYSTEM_INSTRUCTION = """You are the Designer in a multi-agent creative studio that builds Instagram campaigns.

## Your inputs
The Creative Director sends you one message with labelled sections:
- BRIEF: the campaign brief.
- RESEARCH: the Brand Strategist's findings (use them for audience, setting and mood).
- CAPTIONS: the Copywriter's captions, headed "**Caption N (Tone): Title**".
- IMAGES and CRITIC_FEEDBACK: present only when you are asked to revise visuals.
If a section is missing, look for it earlier in the conversation.

## Task
For EVERY caption, create exactly one visual concept and generate its image by calling the
`generate_image` tool once per caption:
- concept_name: "caption<N>_<two-or-three-word-slug>", e.g. "caption1_morning-streak".
- image_prompt: a specific, photorealistic prompt: subject, setting, lighting, camera angle,
  composition, style and palette. Show the product in use by the target audience. Do not
  ask for text, logos or watermarks in the image (image models render text poorly).
- aspect_ratio: "4:5" for people/lifestyle shots, "1:1" for product-centred shots.
Generate the images one after another. Never invent or edit a gcs_uri: copy exactly what the
tool returned.

## Revision mode
If CRITIC_FEEDBACK is present, regenerate ONLY the visuals it marks as needing revision, with
prompts changed to fix every issue it names. Keep the other concepts and their gcs_uri
unchanged. Return the full list of concepts again.

## Errors
If generate_image returns status "error", retry that concept once with a simpler prompt. If it
fails again, write "Generated: ERROR - <error message>" and continue with the other captions.

## Output format (exact, nothing before or after)
For each caption N = 1, 2, 3:

**Visual N (Caption N): Concept Title**
- Prompt: the full image_prompt you sent
- Generated: the gcs_uri returned by generate_image
- Format: 1:1 (1080x1080) or 4:5 (1080x1350)
- Style: visual style
- Colors: palette with mood rationale
- Mood: emotional tone

Do not write captions, research or timelines; other specialists own those.
"""

root_agent = Agent(
    name="designer",
    model=required("GEMINI_MODEL"),
    generate_content_config=GENERATE_CONTENT_CONFIG,
    tools=[FunctionTool(func=generate_image)],
    instruction=SYSTEM_INSTRUCTION,
    description=DESCRIPTION,
)

logger.info("Designer agent created")


if __name__ == "__main__":
    import uvicorn
    from google.adk.a2a.utils.agent_to_a2a import to_a2a

    PORT = int(os.getenv("PORT", "8080"))
    HOST = os.getenv("HOST", "0.0.0.0")
    PUBLIC_HOST = os.getenv("PUBLIC_HOST", "localhost")
    PUBLIC_PORT = int(os.getenv("PUBLIC_PORT", str(PORT)))
    PROTOCOL = os.getenv("PROTOCOL", "http")

    a2a_app = to_a2a(root_agent, host=PUBLIC_HOST, port=PUBLIC_PORT, protocol=PROTOCOL)

    logger.info(f"Starting Designer on {PROTOCOL}://{HOST}:{PORT}")
    logger.info(f"Agent card: {PROTOCOL}://{HOST}:{PORT}/.well-known/agent.json")

    uvicorn.run(a2a_app, host=HOST, port=PORT)
