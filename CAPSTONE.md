# Capstone requirements map

Working checklist: every graded requirement, where it lives in the code, and how we prove it.
Source: the capstone rubric, problem statement and milestones/FAQ (course material, not committed).
Status: `[ ]` todo · `[~]` partial · `[x]` verified. Evidence for every tick: [docs/verification.md](docs/verification.md).

Code lives at the repo root (moved from `workshop/starter/` in P0; upstream docs in `workshop/` still use the old paths).

## 1. Orchestration (20%) — `agents/creative_director/`

- [x] Each specialist URL read from env (`*_AGENT_URL`) → `RemoteA2aAgent` → `AgentTool` (TODO 2)
- [x] Order enforced: Strategist → Copywriter → Designer → Critic → Project Manager
- [x] Context carried forward as structured input (our context envelope: BRIEF / RESEARCH / CAPTIONS / IMAGES / CRITIC_FEEDBACK)
- [x] Project Manager only called after an APPROVED verdict
- [x] Final answer assembles research, captions, images, review, timeline
- [x] Generation limits + timeouts on the orchestrator (`max_output_tokens`, `HttpOptions.timeout`)
- [x] `App` + `EventsCompactionConfig` (TODO 3), summarizer model from env, not hardcoded

## 2. Quality gate & revision loop (20%) — `agents/critic/`, orchestrator

- [x] Critic output is exactly POSTS REVIEW / VISUALS REVIEW / OVERALL ASSESSMENT, 1–10 scores, APPROVED | NEEDS_REVISION
- [x] `review_image` called once per image, forced JSON (score, approval_status, what_works, issues, suggestions); scores used as-is
- [x] Overall = lowest concept score; any NEEDS_REVISION → overall NEEDS_REVISION; single top fix named
- [x] No images → VISUALS `NOT_REVIEWED`, counted as approved
- [x] Orchestrator parses the verdict programmatically, fail-closed (unparseable → NEEDS_REVISION, never silently APPROVED)
- [x] Owner-aware re-run: posts → Copywriter, visuals → Designer, both → Copywriter then Designer; then re-review
- [x] Revision cap: 2 rounds, then return NOT APPROVED without calling the PM
- [x] Verified: known-good sample → APPROVED, known-bad → NEEDS_REVISION, loop fires ≥1× in a full run

## 3. A2A (15%)

- [x] All five specialists serve a valid agent card at `/.well-known/agent-card.json`
- [x] No specialist logic in the orchestrator (only `RemoteA2aAgent` wrappers)
- [x] Each deployed card inspected with the A2A Inspector (screenshot): 5/5 cards, HTTP 200, "No problems"; evidence in `docs/a2a/` (cards, table, one screenshot per agent)

## 4. Image generation (15%) — `agents/designer/image_gen_tool.py`

- [x] `genai.Client(vertexai=True)` → `GEMINI_IMAGE_MODEL` called directly in the FunctionTool (not as an agent)
- [x] Aspect ratio (1:1 / 4:5) injected into the prompt text; verified visibly different
- [x] Upload to `GCS_IMAGES_BUCKET`, return `gcs_uri` (never bytes)
- [x] ≥1 image per caption concept; quota/transient errors retried
- [x] Critic can read the stored images (bucket IAM for Critic's service account)

## 5. Skills & MCP (10%) — `agents/copywriter/`, `agents/project_manager/`

- [x] Copywriter loads `instagram-copywriting` via `SkillToolset`; three distinct tones, hook, 5–10 hashtags, one CTA each
- [x] Copywriter builds on Strategist output (not a blank page)
- [x] PM always returns a full text timeline (no-Notion branch)
- [~] PM Notion branch via MCP toolset (`@notionhq/notion-mcp-server@1.9.1`): built and tested offline, no live Notion run (optional)
- [x] `handle_notion_error` after_tool_callback rewrites 400/404 into recovery hints; forced-error test

## 6. Reliability & verification (10%)

- [x] Retries + backoff on model and tool calls; orchestrator gets more attempts than specialists (`retry.py`)
- [x] Strategist: research-only, four labelled sections (Audience Insights, Competitive Analysis, Trending Topics, Key Strategic Insights), current year in queries
- [x] Hands-on verification log per agent ([docs/verification.md](docs/verification.md))

## 7. Deployment, code quality, docs (10%)

- [x] Dockerfile per specialist builds and runs on Cloud Run
- [x] `deploy_all_specialists.py` → Cloud Run, writes `*_AGENT_URL` to `.env`
- [x] `deploy_orchestrator.py --action deploy` → Agent Engine, writes `AGENT_ENGINE_ID`
- [x] All behavior from env (text model, image model, region, bucket); no hardcoded model fallbacks
- [~] Notion token + DB IDs in Secret Manager: deploy path in place, unused until Notion is set up
- [x] README: setup, local run, deployed run, verification, sample briefs, teardown
- [x] `teardown_gcp.sh` works with our `.env` (fixed; `--dry-run` verified)
- [x] Demo recording of one full run showing a revision loop (deployed, real images, APPROVED after 1 round; 3 min 20 s)

## Submission gate

- [x] Repo public; `agents/`, `deploy/`, Dockerfiles, `.env.example`, README, demo present (merged to `main`; demo: https://drive.google.com/file/d/1STxKcTAPn80pFZAO_bUJ4hsuBeyYicWW/view?usp=sharing)
- [x] No `.env`, keys, tokens in history (`uvx pre-commit run --all-files` + gitleaks clean)
- [x] Python 3.11/3.12 (pinned 3.12)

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
- [x] `gemini-3.1-flash-image` smoke (`--image`): passed 2026-12-18 after the billing upgrade
- [x] Images bucket `creative-studio-aicap-26-campaign-images` (us-central1): created 2026-12-18

Lessons:
- Gemini 3 thinking tokens count against `max_output_tokens`. Too small a cap returns `text=None` with no error. Size every agent's cap with headroom.
- Since 2026-11-16 the trial credit does not pay for Gemini on Vertex AI: model calls bill to the card. Infra (Cloud Run, GCS, Build, AR, Secret Manager) stays on credit.

## P1-P6 status (code done, live checks pending)

Branches are stacked; each contains the previous: `p0-foundations` -> `p1-strategist` -> `p2-copywriter`
-> `p3-designer` -> `p4-critic` -> `p5-project-manager` -> `p6-creative-director` -> `p7-hardening` -> `p8-deploy`, all merged to `main`. Work from `main`. 142 offline tests pass (`uv run pytest -q`).

| Phase | Agent | Offline | Live check (laptop, costs money) |
|---|---|---|---|
| P1 | Brand Strategist | 18 tests | PASS 2026-12-18: 4 sections, 5/5 queries dated 2026, 4 sources |
| P2 | Copywriter + Skill | 12 tests | PASS 2026-12-18: 3 distinct tones; load_skill + caption-formulas.md used |
| P3 | Designer | 17 tests | PASS 2026-12-18 (placeholder mode): 3/3 in bucket, 4:5=1080x1350, 1:1=1080x1080 |
| P4 | Critic + verdict | 34 tests | PASS 2026-12-18 (copy only): strong 9/10 APPROVED, weak 2/10 NEEDS_REVISION |
| P5 | Project Manager | 25 tests | PASS 2026-12-18 (text only): dated plan, 10 tasks |
| P6 | Creative Director | 17 tests incl. a full offline campaign with one revision | local A2A stack: `bash scripts/local_stack.sh start` (cards verified offline) |

Design notes worth knowing:
- Orchestration rules live in code (`creative_director/orchestration.py`): the envelope is rebuilt from
  session state before every specialist call; out-of-order calls, revising an approved part, going past
  the 2-round cap and planning an unapproved campaign return `BLOCKED: <reason>`.
- Agent `instruction` must be a plain string (the A2A card builder reads it); per-request text such as
  today's date goes in a `before_model_callback`. `tests/test_agent_cards.py` guards this.
- Specialists read the **context envelope** (BRIEF / RESEARCH / CAPTIONS / IMAGES / CRITIC_FEEDBACK) from
  the message they are sent: over A2A a remote agent does not see the orchestrator's history.
- Captions are headed `**Caption N (Tone): Title**`, visuals `**Visual N (Caption N): Title**`, so the
  Critic and orchestrator can address them by number.
- The Critic's verdict is rebuilt in code (`critic/guard.py`) from the actual review_image results;
  `verdict.py` is the single, fail-closed grammar, byte-identical in critic/ and creative_director/.
- Image status is derived from score (>= 7 APPROVED) in code, never from the model's label.

## Morning checklist (owner: Sri Harsha)

Run on the laptop, from the repo root, in this order. Paste back only PASS/FAIL lines and errors.

0. RESOLVED 2026-12-18 (billing account upgraded; smoke 5/5 after ~1h). Was: Gemini on Vertex returns 403 "eligible paid billing account" on every model while the
   billing account is a free trial. Owner is upgrading to a paid account and lowering the Vertex cap to INR 400.
   Re-run `scripts/smoke_models.py` 5x after ~10 min; continue only at 5/5 PASS. If still 403: support case.
1. `git fetch origin && git switch main && git pull && uv sync && uv run pytest -q`  (free; expect 142 passed)
2. `uv run python scripts/verify_strategist.py`  (few rupees)
3. `uv run python scripts/verify_copywriter.py`  (few rupees)
4. Create the bucket (approve the small storage cost):
   `gcloud storage buckets create gs://creative-studio-aicap-26-campaign-images --location=us-central1 --uniform-bucket-level-access --public-access-prevention`
5. Add to `.env`: `DESIGNER_IMAGE_MODE=placeholder`, then `uv run python scripts/verify_designer.py`  (text only)
6. Decide: run `DESIGNER_IMAGE_MODE=real uv run python scripts/verify_designer.py` once (3 images, a few rupees each)?
7. `uv run python scripts/verify_critic.py`  (copy only), then again with `--image <gs://...>` for 1-2
   URIs printed by step 5 or 6. Placeholder images should come back NEEDS_REVISION.
7b. `uv run python scripts/verify_pm.py`  (pennies; text-only plan)
7c. Full local campaign over A2A: `bash scripts/local_stack.sh start`, then in another terminal
    `source .local-stack.env && uv run adk web agents`, pick creative_director, send the EcoFlow brief.
    Stop with `bash scripts/local_stack.sh stop`.
8. Decisions for me: merge P0-P4 into `main` (public default branch) now or after P6? Keep `verification/`
   evidence files out of git (current) or commit selected ones as grading evidence?

Known risks to watch in those runs:
- `review_image` reads images via Vertex AI (Part.from_uri). If it errors with 403/permission, the Vertex AI
  service agent needs read access on the bucket; tell me and I'll give the exact IAM command.
- The year-in-every-search check may fail if the model writes one query without the year; that is a prompt
  fix, not a code bug.
- `gemini-3.1-flash-image` availability on `global` is still untested (step 6).
- Model catalog lists `gemini-2.5-flash`, but calls return 404 (retired). Listed != usable.

## Phase 7 (hardening) done

- Unsupported product claims: Critic lists them in `Unsupported Claims`; code forces posts NEEDS_REVISION, score <= 6.
  Copywriter instruction forbids inventing integrations, sensors, alerts, prices, stats.
- Failed specialist call -> `ERROR: ... Retry this exact call once` (on_tool_error_callback); second failure ->
  stop and deliver NOT APPROVED. Critic now requires real image links (fail-closed if the Designer produced none).
- Teardown reads GOOGLE_CLOUD_PROJECT / CLOUD_RUN_REGION / GCS_IMAGES_BUCKET, runs vertexai via uv, `--dry-run`.
- Deploy: no GOOGLE_API_KEY, no model fallbacks (refuses to deploy without GEMINI_MODEL).
- Full local A2A campaign (placeholder images) passed 2026-12-18: 2 revision rounds, cap, NOT APPROVED, no plan.
- **Full local A2A campaign with real images passed 2026-12-18 (375 s):** strategist -> copywriter ->
  designer (3 real images) -> critic: posts 6/10 NEEDS_REVISION, `Unsupported Claims: "Drink 16oz within 30
  minutes of light exposure", "Reduce intake 2 hours before sleep" (Caption 2)` -> copywriter revised Caption 2
  only -> critic 9/10 APPROVED -> project_manager -> get_image_links. Final: APPROVED after 1 revision round,
  `APPROVED (code): True`, images 3, planned True. This is the claims rule and the revision loop working live.
  Evidence: `verification/campaign-20261218-135628.md` (laptop; gitignored).

## Phase 8 (deploy) prep, 2026-12-18

- Specialist images install `requirements.lock` (pinned from root uv.lock via `scripts/lock_agents.sh`);
  no gcc/curl; designer's stale uv.lock removed; `.gcloudignore`/`.dockerignore` exclude `.env*`.
  Verified offline: each agent starts from a copy of its own folder with the pinned deps and serves
  its A2A card (5/5). `tests/test_deploy_config.py` guards the pins.
- Cloud Run: timeout 300 -> 600 s (matches RemoteA2aAgent), max instances 10 -> 2.
- Bucket IAM: designer objectCreator + objectViewer, critic objectViewer (compute SA).
- Agent Engine: requirements pinned to tested versions; Agent Engine service agent gets Token Creator on
  the compute SA so get_image_links signs; deploy refuses if a `.env` is inside creative_director/.
- `scripts/run_deployed_campaign.py`: local-style trace against the deployed engine; evidence file.
- **Deployed 2026-12-18 (laptop):** 5/5 Cloud Run services built and serve their cards at https URLs;
  bucket roles granted; Agent Engine created; signing grant applied.
- **First deployed campaign failed, two findings:**
  1. The Director was deployed with `localhost` specialist URLs: the shell still had
     `.local-stack.env` exported and `load_dotenv()` does not override existing env vars. Fix: the
     deploy loads `.env` with `override=True` and refuses any specialist URL that is not https.
  2. An unreachable specialist does not raise: RemoteA2aAgent yields an error event with no content
     and AgentTool returns "". The P7 retry limit (on_tool_error) never fired, and because the model
     reworded the brief each time, every strategist call reset the campaign: 9 calls in 25 s. Fix:
     an empty result counts as a failure; failures and log survive strategist retries until research
     exists; a third call after 2 failures is BLOCKED in code. Also: Agent Engine's session store
     returns counters as floats (0.0), now coerced to int. Regression tests added.
- **Deployed campaign passed (placeholder images), 2026-12-18, 288 s:** Agent Engine -> 5 Cloud Run
  agents over A2A. Round 1: posts 6/10 (claims "medical-grade", "cortisol") + visuals 1/10 -> copywriter
  and designer; round 2: visuals only -> designer; cap reached -> NOT APPROVED, PM not called;
  get_image_links signed=True. Owner-aware revisions, cap and signing all verified in the cloud.
- Done: deployed campaign with real images (18:57, 443 s): visuals 6/10 ("EQUA" logo) -> designer -> APPROVED after 1 round, PM planned, signed links. Recorded as the demo video.
- Done: A2A Inspector check (all cards load); demo linked in README; Critic strong sample re-run.

## Findings from live runs (input to Phase 7)

- Copywriter invented product features not in brief/research ("syncs with Oura/Apple Watch", "haptic
  nudges"). Add an unsupported-claims check to the Critic's posts review so it triggers a revision.
- Real-image run (2026-12-18): the Director's request to the PM invented "Budget: $15,000. Include Notion
  sync." (not in the brief). Fixed in `prompt.py`: never add budget, dates, features or tools the brief
  doesn't state; ask the specialist to label them as assumptions.
- Locally, `get_image_links` returns plain storage.googleapis.com URLs (no SIGNING_SERVICE_ACCOUNT), which
  don't open because the bucket is private. Expected: on Cloud Run / Agent Engine it signs with the service
  account (needs `roles/iam.serviceAccountTokenCreator` on itself). Check in Phase 8.

## Next session: start here

1. Live checks and the real-image campaign all passed (2026-12-18).
3. Phase 8: harden from live-run findings, then deploy (Cloud Run + Agent Engine), bucket IAM for
   Designer/Critic service accounts, README, demo.
4. Later: update the claude.ai design doc (credit text + real env var names).
