# Specialist A2A service for Cloud Run.
# Dependencies come from requirements.lock: the exact versions tested locally (root uv.lock),
# regenerated with scripts/lock_agents.sh. No compiler or curl needed: every dependency ships a wheel.
FROM python:3.12-slim

# Node.js for the Notion MCP server (used only when the NOTION_* settings are present).
# hadolint ignore=DL3008
RUN apt-get update && apt-get install -y --no-install-recommends nodejs npm \
    && rm -rf /var/lib/apt/lists/* \
    && npm install -g @notionhq/notion-mcp-server@1.9.1
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /usr/local/bin/uv
WORKDIR /app

COPY requirements.lock .
RUN uv pip install --system --no-cache -r requirements.lock

COPY . .
RUN useradd -m -u 1000 appuser && chown -R appuser:appuser /app
USER appuser

ENV PYTHONUNBUFFERED=1 PORT=8080 HOST=0.0.0.0
EXPOSE 8080
CMD ["python", "agent.py"]
