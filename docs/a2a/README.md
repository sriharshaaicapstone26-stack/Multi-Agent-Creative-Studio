# A2A evidence: deployed agent cards

The five specialists run as separate A2A servers on Cloud Run (`us-central1`). Each one publishes its
agent card at `/.well-known/agent-card.json`. The cards below were fetched from the deployed services on
2026-12-18 and saved unchanged (pretty-printed) in this folder.

| Agent | Card file | URL host | HTTP | Protocol | Transport | Skills | Fields found |
|---|---|---|---|---|---|---|---|
| `brand_strategist` | [brand-strategist-agent-card.json](brand-strategist-agent-card.json) | `brand-strategist-6y4zukvvxa-uc.a.run.app` | 200 | 0.3.0 | JSONRPC | 2 | name, url, skills, capabilities |
| `copywriter` | [copywriter-agent-card.json](copywriter-agent-card.json) | `copywriter-6y4zukvvxa-uc.a.run.app` | 200 | 0.3.0 | JSONRPC | 5 | name, url, skills, capabilities |
| `designer` | [designer-agent-card.json](designer-agent-card.json) | `designer-6y4zukvvxa-uc.a.run.app` | 200 | 0.3.0 | JSONRPC | 2 | name, url, skills, capabilities |
| `critic` | [critic-agent-card.json](critic-agent-card.json) | `critic-6y4zukvvxa-uc.a.run.app` | 200 | 0.3.0 | JSONRPC | 2 | name, url, skills, capabilities |
| `project_manager` | [project-manager-agent-card.json](project-manager-agent-card.json) | `project-manager-6y4zukvvxa-uc.a.run.app` | 200 | 0.3.0 | JSONRPC | 1 | name, url, skills, capabilities |

Each card's `url` is the public `https://…run.app` address (not localhost), which is what the
Creative Director on Agent Engine connects to.

## A2A Inspector

All five cards were loaded in the [A2A Inspector](https://github.com/a2aproject/a2a-inspector); each shows
"A2A 0.3 · No problems" (card checked against the v0.3 specification). Only the cards were loaded: no
messages were sent to the agents.

- Critic card, with all five agents listed: [../images/a2a-inspector-critic.png](../images/a2a-inspector-critic.png)
- One screenshot per agent:
  [brand_strategist](screenshots/brand-strategist.jpg) ·
  [copywriter](screenshots/copywriter.jpg) ·
  [designer](screenshots/designer.jpg) ·
  [critic](screenshots/critic.jpg) ·
  [project_manager](screenshots/project-manager.jpg)

## Reproduce

```bash
curl -s https://critic-6y4zukvvxa-uc.a.run.app/.well-known/agent-card.json | python3 -m json.tool
```
