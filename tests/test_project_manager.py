"""Offline checks for the Project Manager: both branches, Notion error hints, output contract."""

from __future__ import annotations

import datetime
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from project_manager import agent as pm
from project_manager.notion_errors import handle_notion_error
from project_manager.output_contract import validate_pm_output

ROOT = Path(__file__).resolve().parents[1]


class Tool:
    def __init__(self, name):
        self.name = name


def notion_error(status, code, message="raw"):
    return {"content": [{"type": "text", "text": json.dumps(
        {"object": "error", "status": status, "code": code, "message": message})}], "isError": True}


# ---- handle_notion_error ------------------------------------------------------------

@pytest.mark.parametrize("status,code,needle", [
    (404, "object_not_found", '{"parent": {"database_id": "<id>"}}'),
    (400, "validation_error", "Never set people/person"),
    (401, "unauthorized", "token is invalid"),
    (403, "restricted_resource", "shared with the integration"),
    (429, "rate_limited", "retry this one call once"),
])
def test_known_errors_get_recovery_hints(status, code, needle):
    out = handle_notion_error(Tool("API-post-page"), {}, None, notion_error(status, code))
    text = out["content"][0]["text"]
    assert f"Notion error {status} ({code}) on API-post-page" in text
    assert needle in text and "still deliver the full text timeline" in text


def test_unknown_error_gets_generic_hint():
    out = handle_notion_error(Tool("API-x"), {}, None, notion_error(502, "service_unavailable"))
    assert "Unexpected Notion error" in out["content"][0]["text"]


def test_success_and_other_tools_pass_through():
    ok = {"content": [{"type": "text", "text": json.dumps({"object": "page", "id": "abc"})}]}
    assert handle_notion_error(Tool("API-post-page"), {}, None, ok) is None
    assert handle_notion_error(Tool("generate_image"), {}, None, notion_error(404, "object_not_found")) is None


@pytest.mark.parametrize("weird", [None, "text", [], {"content": []}, {"content": ["x"]},
                                   {"content": [{"type": "text", "text": "not json"}]}])
def test_odd_responses_never_crash(weird):
    assert handle_notion_error(Tool("API-post-page"), {}, None, weird) is None


def test_plain_mcp_error_text_gets_hint():
    resp = {"content": [{"type": "text", "text": "fetch failed: ECONNRESET"}], "isError": True}
    out = handle_notion_error(Tool("API-post-page"), {}, None, resp)
    assert out and "mcp_error" in out["content"][0]["text"]


# ---- instruction ------------------------------------------------------------------

def test_instruction_without_notion():
    text = pm.get_system_instruction()
    assert datetime.date.today().strftime("%B %d, %Y") in text
    assert "Notion not configured - text timeline only." in text
    assert "API-" not in text and "__" not in text


def test_instruction_with_notion_keeps_json_braces():
    text = pm.get_system_instruction("projdb123", "taskdb456")
    assert "Projects database ID: projdb123" in text and "Tasks database ID: taskdb456" in text
    assert '{"database_id": "<id>"}' in text and "__" not in text


def test_instruction_is_static_text_plus_per_request_context():
    # Plain, brace-free text: the A2A agent-card builder reads it as a string.
    assert isinstance(pm.root_agent.instruction, str) and "{" not in pm.root_agent.instruction
    assert pm.root_agent.before_model_callback is not None


def test_notion_server_command(monkeypatch):
    monkeypatch.setattr(pm.shutil, "which", lambda name: "/usr/bin/notion-mcp-server")
    assert pm.notion_server_command() == ("notion-mcp-server", [])
    monkeypatch.setattr(pm.shutil, "which", lambda name: None)
    assert pm.notion_server_command() == ("npx", ["-y", "@notionhq/notion-mcp-server@1.9.1"])


# ---- branches (fresh interpreter so module-level config is re-read) -------------------

def _describe(env: dict[str, str]) -> str:
    code = ("import sys; sys.path.insert(0, 'agents');"
            "from project_manager.agent import root_agent as a;"
            "print(a.model, [type(t).__name__ for t in a.tools],"
            " getattr(a.after_tool_callback, '__name__', None))")
    p = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, **env},
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    return p.stdout.strip().splitlines()[-1]


def test_branch_without_notion_has_no_tools():
    out = _describe({"GEMINI_MODEL": "m", "NOTION_TOKEN": "", "NOTION_PROJECT_DATABASE_ID": "",
                     "NOTION_TASKS_DATABASE_ID": ""})
    assert out == "m [] None"


def test_branch_with_notion_uses_mcp_and_error_callback():
    out = _describe({"GEMINI_MODEL": "m", "NOTION_TOKEN": "ntn_fake", "NOTION_PROJECT_DATABASE_ID": "p",
                     "NOTION_TASKS_DATABASE_ID": "t"})
    assert out == "m ['McpToolset'] handle_notion_error"


def test_partial_notion_config_falls_back_to_text_only():
    out = _describe({"GEMINI_MODEL": "m", "NOTION_TOKEN": "ntn_fake", "NOTION_PROJECT_DATABASE_ID": "p",
                     "NOTION_TASKS_DATABASE_ID": ""})
    assert out == "m [] None"


# ---- output contract ------------------------------------------------------------------

GOOD = """**Project Timeline:**
- Strategy: Dec 18, 2026 - Dec 21, 2026, align on angles
- Launch: Jan 2, 2027 - Jan 6, 2027, publish posts

**Task List:**
| Task | Owner | Deadline | Status |
|---|---|---|---|
| Approve captions | Brand Lead | Dec 20, 2026 | Not started |
| Publish Caption 1 with Visual 1 | Social Media Manager | Jan 2, 2027 | Not started |
| Publish Caption 2 with Visual 2 | Social Media Manager | Jan 4, 2027 | Not started |

**Budget Breakdown:**
- Paid boost: 50%

**Milestones:**
- Jan 2, 2027: first post live

**Notion Status:**
Notion not configured - text timeline only.
"""


def test_good_pm_output_passes():
    r = validate_pm_output(GOOD)
    assert r.ok, r.summary()


@pytest.mark.parametrize("old,new,needle", [
    ("**Notion Status:**", "**Status:**", "missing section Notion Status"),
    ("| Publish Caption 2 with Visual 2 | Social Media Manager | Jan 4, 2027 | Not started |\n", "", "Task List has 2 task rows"),
    ("- Strategy: Dec 18, 2026 - Dec 21, 2026, align on angles\n- Launch: Jan 2, 2027 - Jan 6, 2027, publish posts",
     "- Strategy: next week\n- Launch: soon", "fewer than 2 dates"),
])
def test_bad_pm_output_fails(old, new, needle):
    assert needle in validate_pm_output(GOOD.replace(old, new)).summary()
