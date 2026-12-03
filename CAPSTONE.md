# Capstone requirements map

Working checklist: every graded requirement, where it lives in the code, and how we prove it.
Source: the capstone rubric, problem statement and milestones/FAQ (course material, not committed).
Status: `[ ]` todo · `[~]` in progress · `[x]` verified (with evidence link or note).

Code lives at the repo root (moved from `workshop/starter/` in P0; upstream docs in `workshop/` still use the old paths).

## 1. Orchestration (20%) — `agents/creative_director/`

- [ ] Each specialist URL read from env (`*_AGENT_URL`) → `RemoteA2aAgent` → `AgentTool` (TODO 2)
- [ ] Order enforced: Strategist → Copywriter → Designer → Critic → Project Manager
- [ ] Context carried forward as structured input (our context envelope: BRIEF / RESEARCH / CAPTIONS / IMAGES / CRITIC_FEEDBACK)
- [ ] Project Manager only called after an APPROVED verdict
- [ ] Final answer assembles research, captions, images, review, timeline
- [ ] Generation limits + timeouts on the orchestrator (`max_output_tokens`, `HttpOptions.timeout`)
- [ ] `App` + `EventsCompactionConfig` (TODO 3), summarizer model from env, not hardcoded

## 2. Quality gate & revision loop (20%) — `agents/critic/`, orchestrator

- [ ] Critic output is exactly POSTS REVIEW / VISUALS REVIEW / OVERALL ASSESSMENT, 1–10 scores, APPROVED | NEEDS_REVISION
- [ ] `review_image` called once per image, forced JSON (score, approval_status, what_works, issues, suggestions); scores used as-is
- [ ] Overall = lowest concept score; any NEEDS_REVISION → overall NEEDS_REVISION; single top fix named
- [ ] No images → VISUALS `NOT_REVIEWED`, counted as approved
- [ ] Orchestrator parses the verdict programmatically, fail-closed (unparseable → NEEDS_REVISION, never silently APPROVED)
- [ ] Owner-aware re-run: posts → Copywriter, visuals → Designer, both → Copywriter then Designer; then re-review
- [ ] Revision cap: 2 rounds, then return NOT APPROVED without calling the PM
- [ ] Verified: known-good sample → APPROVED, known-bad → NEEDS_REVISION, loop fires ≥1× in a full run

## 3. A2A (15%)

- [ ] All five specialists serve a valid agent card at `/.well-known/agent.json`
- [ ] No specialist logic in the orchestrator (only `RemoteA2aAgent` wrappers)
- [ ] Each deployed card inspected with the A2A Inspector (screenshot)

## 4. Image generation (15%) — `agents/designer/image_gen_tool.py`

- [ ] `genai.Client(vertexai=True)` → `GEMINI_IMAGE_MODEL` called directly in the FunctionTool (not as an agent)
- [ ] Aspect ratio (1:1 / 4:5) injected into the prompt text; verified visibly different
- [ ] Upload to `GCS_IMAGES_BUCKET`, return `gcs_uri` (never bytes)
- [ ] ≥1 image per caption concept; quota/transient errors retried
- [ ] Critic can read the stored images (bucket IAM for Critic's service account)

## 5. Skills & MCP (10%) — `agents/copywriter/`, `agents/project_manager/`

- [ ] Copywriter loads `instagram-copywriting` via `SkillToolset`; three distinct tones, hook, 5–10 hashtags, one CTA each
- [ ] Copywriter builds on Strategist output (not a blank page)
- [ ] PM always returns a full text timeline (no-Notion branch)
- [ ] PM Notion branch via MCP toolset (`@notionhq/notion-mcp-server@1.9.1`)
- [ ] `handle_notion_error` after_tool_callback rewrites 400/404 into recovery hints; forced-error test

## 6. Reliability & verification (10%)

- [ ] Retries + backoff on model and tool calls; orchestrator gets more attempts than specialists (`retry.py`)
- [ ] Strategist: research-only, four labelled sections (Audience Insights, Competitive Analysis, Trending Topics, Key Strategic Insights), current year in queries
- [ ] Hands-on verification log per agent (`docs/verification.md`, to be written)

## 7. Deployment, code quality, docs (10%)

- [ ] Dockerfile per specialist builds and runs on Cloud Run
- [ ] `deploy_all_specialists.py` → Cloud Run, writes `*_AGENT_URL` to `.env`
- [ ] `deploy_orchestrator.py --action deploy` → Agent Engine, writes `AGENT_ENGINE_ID`
- [ ] All behavior from env (text model, image model, region, bucket); no hardcoded model fallbacks
- [ ] Notion token + DB IDs in Secret Manager
- [ ] README: setup, local run, deployed run, verification, sample briefs, teardown
- [ ] `teardown_gcp.sh` works with our `.env` (starter reads only `GCP_PROJECT_ID`/`PROJECT_ID`, needs fixing)
- [ ] Demo recording of one full run showing a revision loop

## Submission gate

- [ ] Repo public; `agents/`, `deploy/`, Dockerfiles, `.env.example`, README, demo present
- [ ] No `.env`, keys, tokens in history (`uvx pre-commit run --all-files` + gitleaks clean)
- [ ] Python 3.11/3.12 (pinned 3.12)

## Known gaps in the starter (found in P0 review)

1. `creative_director/prompt.py` caps revisions at **1 round and then proceeds to the PM regardless of score**. That contradicts the rubric ("only an approved campaign advances to planning"). Needs our cap policy.
2. Verdict handling is prompt-only ("look for `Status: NEEDS_REVISION`"); the rubric asks for programmatic parsing.
3. 12 places default `GEMINI_MODEL` to `gemini-2.5-flash`; the compaction summarizer hardcodes it too.
4. `deploy/env_utils.py` still forwards `GOOGLE_API_KEY` (we are ADC-only).
5. `deploy/teardown_gcp.sh` ignores `GOOGLE_CLOUD_PROJECT`.
6. Event compaction can summarize away `gcs_uri`s and Critic feedback; the context envelope must survive it.
7. Specialists deploy with `--allow-unauthenticated`: anyone with a URL can trigger paid image generation. Tear down after demos, or add ID-token auth (stretch).

## Decisions

- Revision cap: **2 rounds, then stop unapproved.** At the cap the orchestrator returns research, copy, images and the last review marked NOT APPROVED and does **not** call the Project Manager.
- Repo layout: **starter promoted to repo root** (`agents/`, `deploy/` top-level).

## P0 status (2026-12-03)

Verified on the developer laptop (Linux):
- [x] gcloud account `sriharsha.aicapstone26@gmail.com`, project `creative-studio-aicap-26` (number 695040358486), ADC resolves
- [x] `uv sync` clean on Python 3.12; `uv run adk web agents` starts
- [x] `gemini-3-flash-preview` reachable on `global` via ADC (`scripts/smoke_models.py`: OK, 46 thinking tokens)
- [ ] `gemini-3.1-flash-image` smoke (`--image`): deferred to P3 (costs money)
- [ ] Images bucket `creative-studio-aicap-26-campaign-images` (us-central1): create in P3

Lessons:
- Gemini 3 thinking tokens count against `max_output_tokens`. Too small a cap returns `text=None` with no error. Size every agent's cap with headroom.
- Since 2026-11-16 the trial credit does not pay for Gemini on Vertex AI: model calls bill to the card. Infra (Cloud Run, GCS, Build, AR, Secret Manager) stays on credit.

## Next session: start here

1. Branch `p0-foundations`. Remotes: `origin` = this fork, `upstream` = ANI-IN.
2. Phase 1: Brand Strategist TODOs (`agents/brand_strategist/agent.py`): research-only instruction, `google_search`, four labelled sections, current year injected at runtime (not hardcoded).
3. Replace the `GEMINI_MODEL` → `gemini-2.5-flash` fallbacks with a fail-fast config check (gap 3).
4. P3 cost control: `DESIGNER_IMAGE_MODE=placeholder` uploads a cheap generated PNG to GCS and returns a real `gcs_uri`; `real` calls the image model. Use real only for Designer verification and the demo.
5. Later: update the claude.ai design doc (credit text + real env var names), merge P0 to `main` once the user OKs.
