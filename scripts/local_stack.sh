#!/usr/bin/env bash
# Start the five specialists locally as real A2A servers (one process each), so the
# Creative Director can call them over A2A on your laptop before any cloud deploy.
#
#   bash scripts/local_stack.sh start   # starts them, prints the *_AGENT_URL lines
#   bash scripts/local_stack.sh stop
#
# Then, in another terminal (repo root):
#   source .local-stack.env && uv run adk web agents      # pick creative_director
# Model calls cost money as usual; set DESIGNER_IMAGE_MODE=placeholder in .env for free images.
set -euo pipefail
cd "$(dirname "$0")/.."
LOG_DIR=.local-stack
ENV_FILE=.local-stack.env
AGENTS=("brand_strategist:8101:STRATEGIST_AGENT_URL" "copywriter:8102:COPYWRITER_AGENT_URL"
        "designer:8103:DESIGNER_AGENT_URL" "critic:8104:CRITIC_AGENT_URL" "project_manager:8105:PM_AGENT_URL")

case "${1:-}" in
  start)
    mkdir -p "$LOG_DIR"; : > "$ENV_FILE"
    for entry in "${AGENTS[@]}"; do
      IFS=: read -r name port var <<< "$entry"
      PORT=$port PUBLIC_PORT=$port PUBLIC_HOST=localhost PROTOCOL=http \
        nohup uv run python "agents/$name/agent.py" > "$LOG_DIR/$name.log" 2>&1 &
      echo $! > "$LOG_DIR/$name.pid"
      echo "export $var=http://localhost:$port" >> "$ENV_FILE"
    done
    echo "Waiting for agent cards..."
    for entry in "${AGENTS[@]}"; do
      IFS=: read -r name port var <<< "$entry"
      for _ in $(seq 1 60); do
        curl -sf "http://localhost:$port/.well-known/agent-card.json" > /dev/null && break; sleep 1
      done
      if curl -sf "http://localhost:$port/.well-known/agent-card.json" > /dev/null; then
        echo "  OK   $name  http://localhost:$port"
      else
        echo "  FAIL $name  (see $LOG_DIR/$name.log)"
      fi
    done
    echo; cat "$ENV_FILE"; echo; echo "Next: source $ENV_FILE && uv run adk web agents"
    ;;
  stop)
    for f in "$LOG_DIR"/*.pid; do [ -f "$f" ] && kill "$(cat "$f")" 2>/dev/null || true; rm -f "$f"; done
    echo "stopped"
    ;;
  *) echo "usage: $0 start|stop"; exit 2 ;;
esac
