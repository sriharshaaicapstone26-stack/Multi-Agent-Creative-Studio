# Multi-Agent Creative Studio

One short campaign brief in, a complete Instagram campaign out: audience research, three
captions, real generated images, an automatic quality review with revisions, and a dated
project plan. Six agents built with Google ADK cooperate over the A2A protocol; five run as
independent services on Cloud Run and a Creative Director on Vertex AI Agent Engine
orchestrates them.

> Capstone project built on the [ANI-IN/Multi-Agent-Creative-Studio](https://github.com/ANI-IN/Multi-Agent-Creative-Studio)
> starter (Apache 2.0, see [NOTICE](NOTICE)). The original workshop README is kept in
> [workshop/UPSTREAM_README.md](workshop/UPSTREAM_README.md).

## Contents

- [How it works](#how-it-works)
- [Demo](#demo)
- [What this implementation adds](#what-this-implementation-adds)
- [Repository layout](#repository-layout)
- [Setup](#setup)
- [Configuration](#configuration)
- [Run locally](#run-locally)
- [Deploy to Google Cloud](#deploy-to-google-cloud)
- [Verification](#verification)
- [Sample briefs](#sample-briefs)
- [Teardown](#teardown)
- [Costs](#costs)
- [Troubleshooting](#troubleshooting)

## How it works

```mermaid
flowchart LR
    U([User brief]) --> CD["Creative Director<br/>Agent Engine"]
    CD -- A2A --> BS["Brand Strategist<br/>Cloud Run"]
    CD -- A2A --> CW["Copywriter<br/>Cloud Run<br/>+ ADK Skill"]
    CD -- A2A --> DS["Designer<br/>Cloud Run"]
    CD -- A2A --> CR["Critic<br/>Cloud Run"]
    CD -- A2A --> PM["Project Manager<br/>Cloud Run"]
    BS -. google_search .-> W[(Web)]
    DS -- image model --> GCS[(Cloud Storage)]
    CR -- reads gs:// --> GCS
    PM -. Notion MCP<br/>optional .-> N[(Notion)]
```

| Agent | Runs on | Does |
|---|---|---|
| Brand Strategist | Cloud Run | Research only. Google Search with the current year in every query. Returns Audience Insights, Competitive Analysis, Trending Topics, Key Strategic Insights. |
| Copywriter | Cloud Run | Loads the `instagram-copywriting` ADK Skill and writes exactly 3 captions in distinct tones (hook, 5-10 hashtags, one CTA). Revises from Critic feedback. |
| Designer | Cloud Run | One image per caption. A FunctionTool calls the Gemini image model directly, injects the aspect ratio (1:1 or 4:5) into the prompt, uploads to GCS and returns a `gs://` URI, never bytes. |
| Critic | Cloud Run | Scores the captions and calls `review_image` on every image (forced JSON). Returns the strict `POSTS REVIEW / VISUALS REVIEW / OVERALL ASSESSMENT` verdict with `APPROVED` or `NEEDS_REVISION`. |
| Project Manager | Cloud Run | Dated timeline, task list, budget and milestones for an approved campaign. Optionally creates the project and tasks in Notion through the Notion MCP server. |
| Creative Director | Agent Engine | Wraps each specialist as `RemoteA2aAgent` + `AgentTool` (URLs from env), runs the pipeline and the revision loop, and assembles the final campaign. |

**Pipeline:** brief → Strategist → Copywriter → Designer → Critic → (revise Copywriter and/or
Designer, re-review, at most 2 rounds) → Project Manager → campaign. Only an `APPROVED`
campaign is planned; after 2 failed revision rounds it is returned as `NOT APPROVED`.

## Demo

Full run on the deployed system (Agent Engine plus 5 Cloud Run agents, real Gemini images): the Critic rejects a visual (6/10), the Designer fixes it, and the campaign is APPROVED after 1 revision round (3 min 20 s). Video: https://drive.google.com/file/d/1STxKcTAPn80pFZAO_bUJ4hsuBeyYicWW/view?usp=sharing

## What this implementation adds

Beyond completing the starter's TODOs, the rules the rubric cares about are enforced in
code rather than left to prompts:

- **Context envelope.** Before every specialist call, the orchestrator rewrites the request
  from session state into labelled sections (`BRIEF / RESEARCH / CAPTIONS / IMAGES /
  CRITIC_FEEDBACK`). A remote A2A agent only sees the message it is sent, so nothing depends
  on the LLM copying long outputs, and event compaction cannot drop image links.
  ([`creative_director/orchestration.py`](agents/creative_director/orchestration.py))
- **Fail-closed verdict parsing.** One grammar module parses the Critic's verdict on both
  sides ([`verdict.py`](agents/critic/verdict.py), byte-identical copy in
  `creative_director/`, enforced by a test). Ambiguous output (`NOT APPROVED`, an echoed
  template, a missing section, `6/10 APPROVED`) is never treated as approval.
- **Critic guard.** Code records each `review_image` result, reviews any image the model
  skipped, rebuilds the VISUALS section from the tool results (lowest score wins), derives
  status from score (>= 7), and fails the posts if the Critic lists **unsupported product
  claims** (features or stats not in the brief or research).
  ([`critic/guard.py`](agents/critic/guard.py))
- **Gates.** Out-of-order calls, re-running a specialist whose part was approved, revising
  past the cap, reviewing without real images and planning an unapproved campaign all return
  `BLOCKED: <reason>` without calling the specialist.
- **Owner-aware revisions.** Posts fail → Copywriter; visuals fail → Designer; both → both.
- **Recovery.** Model calls retry with backoff (5 attempts on the orchestrator, 3 on
  specialists). A failed specialist call becomes "retry once"; a second failure stops the run
  and delivers what exists, marked `NOT APPROVED`. Notion errors become recovery hints and
  the text plan is always produced.
- **No hidden defaults.** Every agent stops at start-up if `GEMINI_MODEL` is missing; deploy
  scripts refuse to deploy without it. No API keys anywhere (Application Default Credentials).
- **Cheap development.** `DESIGNER_IMAGE_MODE=placeholder|cached|real` (see
  [Configuration](#configuration)).

## Repository layout

```
agents/
  brand_strategist/   agent.py, output_contract.py, settings.py, retry.py, Dockerfile
  copywriter/         agent.py, skills/instagram-copywriting/ (ADK Skill), Dockerfile
  designer/           agent.py, image_gen_tool.py (Gemini image -> GCS), Dockerfile
  critic/             agent.py, image_review_tool.py, guard.py, verdict.py, Dockerfile
  project_manager/    agent.py, notion_errors.py, output_contract.py, Dockerfile
  creative_director/  agent.py, orchestration.py, verdict.py, prompt.py (Agent Engine)
deploy/               deploy_all_specialists.py, deploy_orchestrator.py, teardown_gcp.sh
scripts/              smoke_models.py, verify_*.py (live checks), local_stack.sh,
                      run_local_campaign.py, run_deployed_campaign.py, lock_agents.sh
tests/                offline tests (no model calls)
run_campaign.py       starter's minimal runner for the deployed Agent Engine
CAPSTONE.md           requirements map, decisions, verification log
```

Each agent folder is its own Cloud Run build context, so small shared modules
(`settings.py`, `verdict.py`) are copied per agent and kept identical by tests.

## Setup

Prerequisites: Python 3.11 or 3.12 (pinned to 3.12), [uv](https://docs.astral.sh/uv/),
the [gcloud CLI](https://cloud.google.com/sdk/docs/install), and a Google Cloud project with
billing enabled. Node.js 18+ only for the optional Notion integration.

> **Billing note:** Gemini on Vertex AI requires an eligible **paid** billing account. On a
> free-trial account calls fail with `403 ... eligible paid billing account`; upgrading the
> billing account fixes it (credits remain usable for other services).

```bash
# 1. APIs
gcloud services enable aiplatform.googleapis.com run.googleapis.com storage.googleapis.com \
  secretmanager.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com

# 2. Auth (Application Default Credentials; no API keys)
gcloud auth login
gcloud auth application-default login
gcloud config set project YOUR_PROJECT_ID
gcloud auth application-default set-quota-project YOUR_PROJECT_ID

# 3. Code and dependencies
git clone https://github.com/sriharshaaicapstone26-stack/Multi-Agent-Creative-Studio.git
cd Multi-Agent-Creative-Studio
uv sync
uvx pre-commit install          # gitleaks + private-key + large-file checks on every commit

# 4. Configuration
cp .env.example .env            # then edit, see below

# 5. Images bucket
gcloud storage buckets create gs://YOUR_PROJECT_ID-campaign-images --location=us-central1 \
  --uniform-bucket-level-access --public-access-prevention

# 6. Check model access
uv run python scripts/smoke_models.py          # add --image to test the image model
```

## Configuration

All behaviour comes from environment variables ([`.env.example`](.env.example)).

| Variable | Required | Meaning |
|---|---|---|
| `GOOGLE_CLOUD_PROJECT` / `GOOGLE_CLOUD_PROJECT_NUMBER` | yes | Your project |
| `GOOGLE_CLOUD_LOCATION` | yes | Model endpoint; `global` for preview models |
| `CLOUD_RUN_REGION` | yes | A real region (e.g. `us-central1`), never `global` |
| `GCS_IMAGES_BUCKET` | yes | Bucket for generated images |
| `GOOGLE_GENAI_USE_VERTEXAI` | yes | `1` |
| `GEMINI_MODEL` | yes | Text model for all agents (tested: `gemini-3-flash-preview`) |
| `GEMINI_IMAGE_MODEL` | yes | Image model for the Designer (`gemini-3.1-flash-image`) |
| `DESIGNER_IMAGE_MODE` | no | `real` (default), `cached` (reuse a small pool of real images), `placeholder` (free local PNG at the right size). Every mode uploads to GCS and returns a real `gs://` URI. |
| `DESIGNER_CACHE_POOL` | no | Real images per aspect ratio before `cached` mode starts reusing (default 3) |
| `SIGNING_SERVICE_ACCOUNT` | no | Service account for signed image links when running the orchestrator locally |
| `*_AGENT_URL` | deploy | Specialist URLs; written by the deploy script (or `scripts/local_stack.sh`) |
| `AGENT_ENGINE_ID`, `AGENT_ENGINE_RESOURCE_NAME` | deploy | Written by `deploy_orchestrator.py` |
| `NOTION_TOKEN`, `NOTION_PROJECT_DATABASE_ID`, `NOTION_TASKS_DATABASE_ID` | no | Enable Notion sync. Stored in Secret Manager at deploy time, never committed. |

## Run locally

**One agent in the dev UI:**

```bash
uv run adk web agents          # open http://localhost:8000 and pick an agent
```

**The full system over A2A on your machine** (five specialist servers + the orchestrator):

```bash
bash scripts/local_stack.sh start                    # specialists on ports 8101-8105
source .local-stack.env
uv run python scripts/run_local_campaign.py          # prints calls, decisions, final status
# or interactively: uv run adk web agents --port 8001, pick creative_director
bash scripts/local_stack.sh stop
```

## Deploy to Google Cloud

```bash
# Five specialists to Cloud Run (sequential, about 15-25 min; writes *_AGENT_URL into .env)
uv run python deploy/deploy_all_specialists.py

# Creative Director to Agent Engine (about 5-10 min; writes AGENT_ENGINE_RESOURCE_NAME into .env)
uv run python deploy/deploy_orchestrator.py --action deploy

# One campaign against the deployed system, with the same readable trace as the local run
uv run python scripts/run_deployed_campaign.py
```

What the deploy does:

- **Builds** each specialist from its own folder. The image installs `requirements.lock`, the exact
  versions the local tests ran (regenerate with `scripts/lock_agents.sh`; `tests/test_deploy_config.py`
  fails if they drift). `.gcloudignore` keeps `.env` files out of the upload.
- **Runs** each service with `PUBLIC_HOST`/`PUBLIC_PORT=443`/`PROTOCOL=https`, so the agent card
  advertises its real URL; a 600 s request timeout (three images or three reviews fit); at most 2 instances.
- **Grants** bucket access to the services' account: the Designer gets create + read/list (read/list is
  for `cached` mode), the Critic gets read.
- **Deploys** the Director to Agent Engine with the same pinned versions, then lets the Agent Engine
  service agent sign image links as the compute service account, so `get_image_links` returns
  signed HTTPS links that open in a browser for 1 hour.
- **Notion (optional):** if `NOTION_*` is set, the values go to Secret Manager and are injected into
  the Project Manager; they never appear in env vars or images.

The Designer deploys with the `DESIGNER_IMAGE_MODE` in `.env`. Switch it later without rebuilding:

```bash
gcloud run services update designer --region us-central1 --update-env-vars DESIGNER_IMAGE_MODE=real
```

The specialists are deployed with `--allow-unauthenticated` so the orchestrator and the A2A
Inspector can fetch their agent cards. Anyone with a URL can then trigger model calls; the
2-instance cap limits that, and you should tear down after the demo.

## Verification

There are two layers.

**Offline tests (free, no model calls):**

```bash
uv run pytest -q
```

They cover each agent's output contract, the Skill and tool wiring, the image tool in every
mode (fake GCS/Gemini), the verdict grammar's fail-closed cases, the Critic guard through a
real ADK run with a scripted model that skips an image and claims approval, the orchestrator's
gates and revision cap, a full offline campaign with one visual revision, recovery from a
failing specialist, and that every specialist can build its A2A agent card.

**Live checks (real model calls, a few rupees each):**

| Script | Checks |
|---|---|
| `scripts/smoke_models.py [--image]` | Text (and image) model reachable with ADC |
| `scripts/verify_strategist.py` | Four sections in order, no copy drift, search used, every query contains the current year |
| `scripts/verify_copywriter.py` | Strategist → Copywriter: 3 captions in distinct tones; the Skill and a reference file were loaded |
| `scripts/verify_designer.py` | One image per caption, files exist in the bucket, aspect ratio matches, URIs quoted exactly |
| `scripts/verify_critic.py [--image gs://...]` | Strong captions → APPROVED, weak → NEEDS_REVISION, invented claims → NEEDS_REVISION with the claims listed; verdicts parse |
| `scripts/verify_pm.py` | Five sections, dated timeline, task table; Notion calls and hints when configured |
| `scripts/run_local_campaign.py` | The whole pipeline over A2A, with the orchestration log |
| `scripts/run_deployed_campaign.py` | The same trace against the deployed Agent Engine |

Each live script saves its output to `verification/` (not committed by default). **Every result,
with dates, is in [docs/verification.md](docs/verification.md)**, including the bugs that live runs
found and how they were fixed; [CAPSTONE.md](CAPSTONE.md) maps each rubric item to it. Deployed agent cards can be inspected
with the A2A Inspector (`bash workshop/setup_inspector.sh`) at
`<service-url>/.well-known/agent-card.json`.

## Sample briefs

- *Launch campaign for EcoFlow, a smart water bottle that tracks hydration. Target health-conscious millennials.*
- *Promote "Night Shift", a decaf cold brew for people who love coffee after 6pm. Target remote workers aged 25-40.*
- *Launch a summer collection of recycled-plastic sneakers from the brand Loop. Target eco-conscious Gen Z in cities.*
- *Announce a neighbourhood bakery's sourdough subscription with Saturday pick-up. Target young families.*

## Teardown

```bash
bash deploy/teardown_gcp.sh --dry-run    # lists what would be deleted, deletes nothing
bash deploy/teardown_gcp.sh              # asks for "yes", then deletes
```

Deletes the five Cloud Run services, the Agent Engine (if `AGENT_ENGINE_RESOURCE_NAME` is
set), the Artifact Registry repository, the images/staging/source buckets and the Notion
secrets. The Google Cloud project and billing account are left alone.

## Costs

Infrastructure is small (Cloud Run scales to zero; storage is a few images). Model calls are
the main cost: a full campaign is roughly 30-50 text calls plus 3-9 images. Develop with
`DESIGNER_IMAGE_MODE=placeholder`, use a budget alert on the project, and tear down after demos.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `403 ... eligible paid billing account` | Free-trial billing account. Upgrade it; access can take up to an hour to settle. |
| `404 ... Publisher model ... not found` | The model is retired or not on that endpoint. Listed in the catalog does not mean usable; pick a current model in `.env`. |
| Model reply is empty (`text=None`) | Gemini 3 thinking tokens count against `max_output_tokens`; leave headroom. |
| `GEMINI_MODEL is not set` at start-up | Intended: set it in `.env` (locally) or the service's env vars. |
| `address already in use` | Another server holds the port; stop it or use `--port 8001`. |
| Agent server exits with "Failed to build agent card" | The agent's `instruction` must be a plain string (the A2A card builder reads it). Per-request text goes in a `before_model_callback`. |
| Critic `review_image` fails with 403 | Vertex AI must be able to read the bucket; check the bucket is in the same project. |
| Notion `404 object_not_found` | Share each database with the integration (... > Connections) and use `database_id` as the parent. |

## License

Apache 2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE). Starter code and workshop material
by the original authors; agent implementations, orchestration, guards, scripts and tests
added in this repository.
