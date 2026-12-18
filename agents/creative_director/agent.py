import logging
import os

from google.adk.agents import Agent
from google.adk.agents.remote_a2a_agent import AGENT_CARD_WELL_KNOWN_PATH, RemoteA2aAgent
from google.adk.apps import App
from google.adk.apps.app import EventsCompactionConfig
from google.adk.apps.llm_event_summarizer import LlmEventSummarizer
from google.adk.models import Gemini
from google.adk.plugins.logging_plugin import LoggingPlugin
from google.adk.tools import FunctionTool
from google.adk.tools.agent_tool import AgentTool
from google.genai import types

try:
    from .retry import RETRY_CONFIG
    from .display_image_tool import display_image
    from .get_image_links_tool import get_image_links
    from .prompt import render_instruction
    from .settings import required
    from . import orchestration
except ImportError:
    from retry import RETRY_CONFIG
    from display_image_tool import display_image
    from get_image_links_tool import get_image_links
    from prompt import render_instruction
    from settings import required
    import orchestration

logger = logging.getLogger("ai_creative_studio.creative_director")
logger.setLevel(logging.INFO)

# (tool name, env var with the service URL, description the orchestrator sees)
SPECIALISTS = [
    ("brand_strategist", "STRATEGIST_AGENT_URL",
     "Research only: audience insights, competitor angles and trending topics for the brief."),
    ("copywriter", "COPYWRITER_AGENT_URL",
     "Writes exactly 3 Instagram captions in distinct tones; revises them from Critic feedback."),
    ("designer", "DESIGNER_AGENT_URL",
     "Generates one real image per caption, stored in Cloud Storage (returns gs:// URIs)."),
    ("critic", "CRITIC_AGENT_URL",
     "Quality gate: reviews captions and the actual images; returns APPROVED or NEEDS_REVISION."),
    ("project_manager", "PM_AGENT_URL",
     "Builds the timeline, task list and budget for an APPROVED campaign; optional Notion sync."),
]


def agent_card_url(base_url: str) -> str:
    # Use the A2A library's own path constant so the client always asks for the card at the
    # path the specialists' A2A servers publish it.
    return base_url.rstrip("/") + AGENT_CARD_WELL_KNOWN_PATH


def build_specialist_tools() -> tuple[list, list[str]]:
    tools, listed = [], []
    for name, env_var, description in SPECIALISTS:
        url = os.getenv(env_var, "").strip()
        if not url:
            logger.warning("%s is not set: %s will be unavailable", env_var, name)
            continue
        remote = RemoteA2aAgent(name=name, description=description, agent_card=agent_card_url(url))
        tools.append(AgentTool(agent=remote))
        listed.append(f"- **{name}**: {description}")
    return tools, listed


def create_creative_director():
    """The orchestrator agent and its App (compaction + logging) for Agent Engine."""
    model = required("GEMINI_MODEL")
    specialist_tools, listed = build_specialist_tools()
    available = "\n".join(listed) or "No specialist agents configured. Set the *_AGENT_URL variables."
    instruction_text = render_instruction(available)

    generation_config = types.GenerateContentConfig(
        max_output_tokens=20000,  # generation limit (thinking tokens count against it too)
        temperature=0.2,
        http_options=types.HttpOptions(
            retry_options=RETRY_CONFIG,  # 5 attempts: more than the specialists' 3
            timeout=120_000,             # 120 s per model call
        ),
    )

    agent = Agent(
        name="creative_director",
        model=model,
        description="Creative Director orchestrator that coordinates the specialist agents",
        instruction=lambda _ctx: instruction_text,  # InstructionProvider: no brace injection
        tools=[FunctionTool(func=display_image), FunctionTool(func=get_image_links), *specialist_tools],
        generate_content_config=generation_config,
        before_tool_callback=orchestration.before_tool,
        after_tool_callback=orchestration.after_tool,
        on_tool_error_callback=orchestration.on_tool_error,
    )

    # Long five-agent runs grow the event history; compaction summarises old events so the
    # orchestrator stays under the context limit. The campaign itself lives in session state
    # (orchestration.STATE_KEY), so summarising events cannot lose gs:// URIs or feedback.
    compaction_config = EventsCompactionConfig(
        summarizer=LlmEventSummarizer(llm=Gemini(model=model)),
        compaction_interval=3,
        overlap_size=1,
    )
    app = App(
        name="creative_director",
        root_agent=agent,
        events_compaction_config=compaction_config,
        plugins=[LoggingPlugin()],
    )
    return agent, app


root_agent, root_app = create_creative_director()
