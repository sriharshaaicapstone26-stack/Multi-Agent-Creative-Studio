"""Turn failed Notion MCP calls into recovery hints the agent can act on.

Registered as the Project Manager's after_tool_callback. Notion's raw errors are often
misleading (a 404 that says "make sure the page is shared" usually means a database ID
was passed as page_id), so each known status/code gets a concrete next step. The text
timeline never depends on Notion: every hint ends by telling the agent to carry on.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

logger = logging.getLogger("ai_creative_studio.project_manager")

CONTINUE = ("If this cannot be fixed with one retry, stop using Notion, report the failure in "
            "**Notion Status**, and still deliver the full text timeline.")

HINTS: dict[tuple[int, str], str] = {
    (404, "object_not_found"): (
        "You probably passed a database ID as page_id. Use "
        '{"parent": {"database_id": "<id>"}}, not {"parent": {"page_id": "<id>"}}. If the ID is '
        "right, the database is not shared with the integration (Notion: ... menu > Connections)."),
    (400, "validation_error"): (
        "A property name or type does not match the database schema. Re-read the schema with the "
        "retrieve-database tool and use only properties that exist. Never set people/person "
        "properties. For relations set only {\"relation\": [{\"id\": \"<page-id>\"}]}; if it still "
        "fails, retry without the relation property."),
    (401, "unauthorized"): "The Notion token is invalid or revoked. This cannot be fixed by retrying.",
    (403, "restricted_resource"): (
        "The integration lacks access or capabilities. The database must be shared with the "
        "integration, and the integration needs insert/update content capabilities."),
    (429, "rate_limited"): "Notion is rate limiting. Wait briefly and retry this one call once.",
    (409, "conflict_error"): "A concurrent edit conflicted. Retry this one call once.",
}
FALLBACK_BY_STATUS = {400: HINTS[(400, "validation_error")], 404: HINTS[(404, "object_not_found")]}


def _error_payload(tool_response: Any) -> Optional[dict]:
    """Extract Notion's JSON error from an MCP tool result, or None if it isn't one."""
    if not isinstance(tool_response, dict):
        return None
    content = tool_response.get("content") or []
    text = content[0].get("text", "") if content and isinstance(content[0], dict) else ""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        if tool_response.get("isError") and text:
            return {"status": 0, "code": "mcp_error", "message": text[:500]}
        return None
    if not isinstance(data, dict):
        return None
    status = data.get("status")
    is_error = data.get("object") == "error" or (isinstance(status, int) and status >= 400)
    if not is_error or not isinstance(status, int):
        return None
    return data


def handle_notion_error(tool, args: dict, tool_context, tool_response: Any) -> Optional[dict]:
    """after_tool_callback: replace a Notion error with a recovery hint; pass everything else."""
    if not getattr(tool, "name", "").startswith("API-"):
        return None
    data = _error_payload(tool_response)
    if data is None:
        return None
    status, code = data.get("status", 0), data.get("code", "")
    hint = HINTS.get((status, code)) or FALLBACK_BY_STATUS.get(status) or (
        "Unexpected Notion error. Check the arguments against the database schema.")
    logger.warning("Notion %s (%s) on %s: injecting recovery hint", status, code, tool.name)
    return {"content": [{"type": "text", "text": (
        f"Notion error {status} ({code}) on {tool.name}: {data.get('message', '')}\n"
        f"Recovery hint: {hint}\n{CONTINUE}")}], "isError": True}
