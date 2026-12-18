import datetime
import logging
import os
import shutil

from dotenv import load_dotenv
from google.adk.agents import Agent

try:
    from .retry import GENERATE_CONTENT_CONFIG
    from .notion_errors import handle_notion_error
    from .settings import required
except ImportError:
    from retry import GENERATE_CONTENT_CONFIG
    from notion_errors import handle_notion_error
    from settings import required

load_dotenv()

logger = logging.getLogger("ai_creative_studio.project_manager")

NOTION_MCP_PACKAGE = "@notionhq/notion-mcp-server@1.9.1"

DESCRIPTION = (
    "Campaign project manager. Turns an APPROVED campaign (captions, visuals, review) into a "
    "dated timeline, task list, budget and milestones; optionally creates the project and tasks "
    "in Notion through the Notion MCP server. Always returns the text plan."
)

_BASE = """You are the Project Manager in a multi-agent creative studio that builds Instagram campaigns.
Today's date is given at the end of these instructions. Start every timeline from today.

## Your inputs
One message from the Creative Director with labelled sections: BRIEF, CAPTIONS, IMAGES
(gs:// or https links per visual) and CRITIC_FEEDBACK (the approved review). Plan the work for
exactly these approved captions and visuals; refer to them as Caption N / Visual N.

## Plan
- Phases: Strategy, Creation, Review, Launch (add Post-launch Monitoring if useful).
- A realistic 2-4 week schedule from today with concrete dates (e.g. "Dec 22, 2026").
- Owners are roles (Social Media Manager, Copywriter, Designer, Brand Lead, Community Manager),
  never real people's names.
- Schedule each of the 3 posts on its own day in the Launch phase.
- Budget: a sensible split by category with percentages; if the brief gives no budget, use
  percentages only and say so. Do not invent prices.

## Output format (exact, these five sections in this order, nothing before or after)

**Project Timeline:**
- Phase name: start date - end date, one-line goal

**Task List:**
| Task | Owner | Deadline | Status |
|---|---|---|---|
| ... | ... | ... | Not started |
(at least 8 tasks covering all phases, including one "Publish Caption N with Visual N" per post)

**Budget Breakdown:**
- Category: share and rationale

**Milestones:**
- Date: checkpoint

**Notion Status:**
See "Notion status rule" at the end of these instructions.
"""

_NO_NOTION = "Notion status rule: write exactly: Notion not configured - text timeline only."

_NOTION = """Notion status rule: one line, "Project and N tasks created in Notion" with the project page URL, or what failed.

## Notion (optional sync, after you have planned)
Projects database ID: __PROJECT_DB__
Tasks database ID: __TASKS_DB__
Persist the project and its tasks with the Notion tools (names start with "API-"; call them
directly by their exact names).
1. First read each database's schema with the retrieve-database tool. Use only property names
   and types that exist in the schema.
2. Create the project page in the projects database, then one page per task in the tasks database.
3. Always set the parent as {"database_id": "<id>"}, never page_id.
4. Never set people/person properties (integration tokens cannot assign users).
5. For a relation from task to project set only {"relation": [{"id": "<project-page-id>"}]}.
   If creating a task fails on the relation, retry once without it.
6. If image links are given, add them to the project page body as a bulleted list under a
   "Generated Images" heading.
7. If a tool returns a "Recovery hint", follow it. If Notion still fails, stop using Notion and
   report it under Notion Status.
Write your final answer only after all Notion calls are done or have failed. The text plan
is the primary deliverable either way."""


def notion_config() -> tuple[str, str, str] | None:
    token = os.getenv("NOTION_TOKEN", "").strip()
    project_db = os.getenv("NOTION_PROJECT_DATABASE_ID", "").strip()
    tasks_db = os.getenv("NOTION_TASKS_DATABASE_ID", "").strip()
    return (token, project_db, tasks_db) if token and project_db and tasks_db else None


def dynamic_context(project_database_id=None, tasks_database_id=None) -> str:
    """Per-request part: today's date and the Notion rules (which contain JSON braces)."""
    notion = (_NOTION.replace("__PROJECT_DB__", project_database_id)
              .replace("__TASKS_DB__", tasks_database_id)) if project_database_id else _NO_NOTION
    return f"Today's date is {datetime.date.today().strftime('%B %d, %Y')}.\n\n{notion}"


def get_system_instruction(project_database_id=None, tasks_database_id=None) -> str:
    """The full instruction as the model sees it (static text + per-request context)."""
    return _BASE + "\n" + dynamic_context(project_database_id, tasks_database_id)


def _context_callback(project_db=None, tasks_db=None):
    # The agent's `instruction` stays plain, brace-free text: the A2A agent-card builder
    # reads it as a string, and ADK treats {name} in it as a state placeholder. The date
    # and Notion rules are appended on every model request instead, so "today" never goes
    # stale on a long-running Cloud Run container.
    def add_context(callback_context, llm_request) -> None:
        llm_request.append_instructions([dynamic_context(project_db, tasks_db)])
        return None
    return add_context


def notion_server_command() -> tuple[str, list[str]]:
    """The global binary in the container; npx on a laptop without it."""
    if shutil.which("notion-mcp-server"):
        return "notion-mcp-server", []
    return "npx", ["-y", NOTION_MCP_PACKAGE]


def create_project_manager_agent():
    """Text-only agent without Notion credentials; Notion MCP toolset when all three are set."""
    model = required("GEMINI_MODEL")
    config = notion_config()
    if config is None:
        logger.warning("Notion credentials not set: running without Notion integration")
        return Agent(
            name="project_manager",
            model=model,
            generate_content_config=GENERATE_CONTENT_CONFIG,
            instruction=_BASE,
            before_model_callback=_context_callback(),
            description=DESCRIPTION,
        )

    from google.adk.tools.mcp_tool import McpToolset, StdioConnectionParams
    from mcp import StdioServerParameters

    token, project_db, tasks_db = config
    logger.info("Notion configured: projects db %s..., tasks db %s...", project_db[:6], tasks_db[:6])
    command, args = notion_server_command()
    notion_toolset = McpToolset(
        connection_params=StdioConnectionParams(
            server_params=StdioServerParameters(
                command=command,
                args=args,
                env={"NOTION_TOKEN": token, "PATH": os.environ.get("PATH", ""),
                     "HOME": os.environ.get("HOME", "/tmp")},
            ),
            timeout=30.0,
        )
    )
    return Agent(
        name="project_manager",
        model=model,
        generate_content_config=GENERATE_CONTENT_CONFIG,
        instruction=_BASE,
        before_model_callback=_context_callback(project_db, tasks_db),
        description=DESCRIPTION,
        tools=[notion_toolset],
        after_tool_callback=handle_notion_error,
    )


root_agent = create_project_manager_agent()
logger.info("Project Manager agent created")


if __name__ == "__main__":
    import uvicorn
    from google.adk.a2a.utils.agent_to_a2a import to_a2a

    PORT = int(os.getenv("PORT", "8080"))
    HOST = os.getenv("HOST", "0.0.0.0")
    PUBLIC_HOST = os.getenv("PUBLIC_HOST", "localhost")
    PUBLIC_PORT = int(os.getenv("PUBLIC_PORT", str(PORT)))
    PROTOCOL = os.getenv("PROTOCOL", "http")

    a2a_app = to_a2a(root_agent, host=PUBLIC_HOST, port=PUBLIC_PORT, protocol=PROTOCOL)

    logger.info(f"Starting Project Manager on {PROTOCOL}://{HOST}:{PORT}")
    logger.info(f"Agent card: {PROTOCOL}://{HOST}:{PORT}/.well-known/agent.json")

    uvicorn.run(a2a_app, host=HOST, port=PORT)
