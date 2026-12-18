# Verification log

What was verified, how, and what it showed. Offline tests run in CI-style with no model calls;
live checks call real Gemini models on Vertex AI (project `creative-studio-aicap-26`, text model
`gemini-3-flash-preview`, image model `gemini-3.1-flash-image`). Live runs write a transcript to
`verification/<kind>-<timestamp>.md` (kept out of git; the results are copied here).

Status: **PASS** verified · **PARTIAL** verified in part (gap stated) · **PENDING** not yet run.

## Offline test suite

`uv run pytest -q` → **142 passed** (no network, no credentials). Highlights:

| Area | Tests | What they prove |
|---|---|---|
| Orchestration gates | `test_orchestration.py` | out-of-order calls BLOCKED; PM only after APPROVED; context envelope per specialist; owner-aware revisions; cap of 2 rounds; unreadable verdict fails closed; Critic needs real image links |
| Full campaigns (scripted LLMs) | `test_orchestration.py` | one visual revision then approval; a failing specialist is retried once, then stopped; empty A2A results count as failures, even with reworded retries |
| Critic verdict | `test_verdict.py`, `test_critic.py` | strict grammar; negated/ambiguous status rejected; visuals rebuilt from `review_image` scores (lowest wins); unsupported claims force posts NEEDS_REVISION, score ≤ 6 |
| Specialist contracts | `test_brand_strategist.py`, `test_copywriter.py`, `test_designer.py`, `test_project_manager.py` | four strategist sections; 3 captions, distinct tones, 5–10 hashtags, one CTA; aspect ratios and create-only GCS upload; PM timeline, tasks, Notion error hints |
| A2A cards | `test_agent_cards.py` | every specialist builds a valid A2A agent card |
| Deploy config | `test_deploy_config.py`, `test_settings_copies.py`, `test_verdict_copies.py` | images and Agent Engine pin the tested versions; `.env` never uploaded; shared modules identical per agent |

## Live checks per specialist (laptop, 2026-12-18)

| Check | Command | Result |
|---|---|---|
| Model access | `scripts/smoke_models.py --image` | PASS: text and image (5/5 after billing upgrade) |
| Brand Strategist | `scripts/verify_strategist.py` | PASS: 4 sections in order; 5/5 search queries contain 2026; 4 sources |
| Copywriter | `scripts/verify_copywriter.py` | PASS: 3 distinct tones; called `load_skill` and `load_skill_resource` (`references/caption-formulas.md`) |
| Designer | `scripts/verify_designer.py` (placeholder) | PASS: 3/3 images in the bucket; 4:5 → 1080×1350, 1:1 → 1080×1080; URIs quoted exactly |
| Critic | `scripts/verify_critic.py` | PASS for weak (1–2/10 NEEDS_REVISION) and invented claims (Apple Watch / Oura / 40% listed, NOT approved). Strong sample: first run 9/10 APPROVED; after the claims rule the old sample was correctly rejected for its own unsupported claims, so the sample was rewritten to brief-only facts (re-run 2026-12-18: strong 8/10 APPROVED, weak 1/10 NEEDS_REVISION, invented 4/10 NOT approved; all PASS) |
| Project Manager | `scripts/verify_pm.py` | PASS: dated timeline, 10 tasks, text-only Notion status |

## Full campaigns

| Run | Where | Images | Result |
|---|---|---|---|
| 2026-12-18, 272 s | local A2A stack (`scripts/local_stack.sh` + `run_local_campaign.py`) | placeholder | strategist → copywriter → designer → critic → (designer + critic) × 2; visuals 1/10 each round; cap reached; **NOT APPROVED**, PM not called. Proves the loop and the cap |
| 2026-12-18, 375 s | local A2A stack | real | critic: posts 6/10 with `Unsupported Claims: "Drink 16oz within 30 minutes…", "Reduce intake 2 hours before sleep"` → copywriter revised Caption 2 only → critic 9/10 → **APPROVED after 1 revision round**, PM planned, 3 real images |
| 2026-12-18, first try | deployed | placeholder | FAILED: Director deployed with localhost URLs; exposed a retry loop. Both fixed (see below) |
| 2026-12-18, 288 s | **deployed** (Agent Engine → Cloud Run) | placeholder | round 1: posts 6/10 (claims "medical-grade", "cortisol") + visuals 1/10 → copywriter and designer; round 2: visuals only → designer; cap reached → **NOT APPROVED**, PM not called; `get_image_links` returned signed URLs |
| 2026-12-18 18:57, 443 s (the recorded demo) | **deployed** | real | critic: visuals 6/10 (Visual 1 showed an "EQUA" logo instead of EcoFlow) → designer revised all three → critic **APPROVED after 1 revision round** → PM planned; `get_image_links` signed=True; 3 real images in the bucket. Saved as `verification/deployed-campaign-20261218-185728.md`. Recorded in a 3 min 20 s video: Cloud Run services, the Critic's agent card, Agent Engine, the run (replayed at reading pace from the real session output), the approved images and the bucket |

## Deployment

| Check | Result |
|---|---|
| `deploy/deploy_all_specialists.py` | PASS: 5/5 services built from their own folders and deployed (us-central1), URLs written to `.env` |
| Agent cards over HTTPS | PASS: `/.well-known/agent-card.json` returns the right name and `https://…run.app` URL for all 5 |
| Bucket IAM | PASS: designer objectCreator + objectViewer; critic objectViewer (the Critic reviewed real images) |
| `deploy/deploy_orchestrator.py --action deploy` | PASS: Agent Engine created with pinned requirements; signing grant applied |
| Signed image links on Agent Engine | PASS: `signed=True` in the deployed run |
| `deploy/teardown_gcp.sh --dry-run` | PASS: lists the resources, deletes nothing |
| A2A Inspector | PASS: all 5 deployed cards load in the A2A Inspector; screenshot: [critic card](images/a2a-inspector-critic.png) |
| Notion MCP, live | PENDING (optional): branch and error handler covered offline; no live Notion run |

## Bugs that verification found (and the fix)

| Found by | Problem | Fix |
|---|---|---|
| smoke test | thinking tokens used up `max_output_tokens=16`, text came back empty but reported PASS | 1024 tokens; empty text fails |
| first A2A start | `AgentCardBuilder` needs a string instruction; dynamic instructions crashed `to_a2a` | static instruction + `before_model_callback`; card test per agent |
| live copywriter | invented features ("syncs with Oura/Apple Watch", "haptic nudges") | Critic lists unsupported claims; code forces NEEDS_REVISION, score ≤ 6; copywriter told not to invent |
| local campaign | Critic was allowed after a designer attempt with no images | Critic requires real image links |
| real campaign | Director invented a budget and "Notion sync" for the PM | instruction: never add facts the brief doesn't give |
| deployed run | stale shell exports put localhost URLs into the deployed Director | deploy reads `.env` with override; refuses non-https URLs |
| deployed run | an unreachable A2A agent returns "" instead of raising, so the retry limit never fired (9 calls) | empty result = failure; counter survives reworded retries; third call BLOCKED |
| deployed run | Agent Engine returns counters as floats | coerced to int |
| cleanup | SDK renamed `delete(resource_name=)` to `delete(name=)` | fixed, `force=True` for sessions |

## Secrets

`uvx pre-commit run --all-files` (gitleaks, private-key check, large files): PASS. No `.env`, key or
PEM file has ever been committed (checked across all branches' history). Only `NOTION_TOKEN` would be
a secret; the deploy stores it in Secret Manager, never in env vars or images.
