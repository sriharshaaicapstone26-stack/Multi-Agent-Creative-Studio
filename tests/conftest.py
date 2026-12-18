"""Test defaults: tests never call a model, so a placeholder model name is enough.
Set before any agent package is imported (agent modules read config at import time)."""

import os

os.environ.setdefault("GEMINI_MODEL", "test-model")
os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "1")
