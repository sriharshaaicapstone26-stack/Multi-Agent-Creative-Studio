"""Fail-fast environment settings.

Why this file exists: the starter fell back to a hardcoded model name when
GEMINI_MODEL was unset, so a missing variable silently ran the wrong model.
Here a missing required variable stops the agent at startup with a clear message.

Each agent keeps its own copy of this file because Cloud Run builds every agent
from its own folder (deploy runs `gcloud run deploy --source=.` per agent), so a
shared module outside the folder would not exist in the container.
tests/test_settings_copies.py keeps the copies identical.
"""

from __future__ import annotations

import os


class MissingSettingError(RuntimeError):
    """A required environment variable is unset or still a placeholder."""


def required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value or value.startswith("your-"):
        raise MissingSettingError(
            f"{name} is not set. Add it to .env (local) or the service's env vars (Cloud Run)."
        )
    return value


def optional(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip() or default
