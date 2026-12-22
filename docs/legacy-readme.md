> This describes VideoForge before the unified studio (ComfyUI and Wan2GP clip films). It is kept for reference. Start with the [current README](../README.md).

# VideoForge

A production-grade local-first AI video studio that researches online trends, generates original video story ideas with multi-AI judging, plans scenes and shots, renders video stills and video clips via ComfyUI, manages LoRAs and character/style references, and can run autonomously overnight — delivering finished outputs plus a morning report by the time you wake up.

---

## Table of Contents

1. [What This App Does](#1-what-this-app-does)
2. [System Architecture](#2-system-architecture)
3. [Prerequisites](#3-prerequisites)
4. [First-Time Setup](#4-first-time-setup)
5. [Configuration Reference](#5-configuration-reference)
6. [Running the Application](#6-running-the-application)
7. [CLI Reference](#7-cli-reference)
8. [UI Pages Guide](#8-ui-pages-guide)
9. [ComfyUI Integration](#9-comfyui-integration)
10. [LoRA & Asset Management](#10-lora--asset-management)
11. [OpenClaw Integration](#11-openclaw-integration)
12. [Overnight Autonomous Mode](#12-overnight-autonomous-mode)
13. [Performance Profiles](#13-performance-profiles)
14. [Troubleshooting](#14-troubleshooting)
15. [Project Structure](#15-project-structure)

---

## 1. What This App Does

VideoForge operates in two main modes:

**Mode A — Trend-Driven Autonomous**
The system researches what people currently care about online, clusters trending topics, transforms them into original anime concepts, evaluates each concept with a panel of AI judges (Writer, Critic, Audience Appeal Judge, Production Feasibility Judge, Final Selector), selects the strongest idea, then plans and renders scenes autonomously — all while you sleep.

**Mode B — User-Driven Creator**
You supply the idea, script, character references, style references, or LoRAs. The system uses the same full production engine but skips or modifies the trend research stage.

You can always override an AI-picked concept with your own idea regardless of which mode you are in.

**Core capabilities:**

- Web trend research (Google Trends, News APIs, YouTube, Reddit, GDELT, Tavily)
- Multi-AI story committee (configurable Anthropic / OpenAI / Google / Ollama backends)
- Full project planner: scene plan, shot plan, asset plan, audio plan
- ComfyUI-backed still image and video generation
- Continuity manager with drift detection across clips
- Character reference packs, style reference packs, external LoRA management
- Local LoRA training via kohya-ss subprocess
- Audio narration (edge-tts), subtitle generation (SRT/VTT), FFmpeg muxing
- Durable job system with 17 stages, retry, resume, cancel
- Overnight pipeline with morning report (JSON, Markdown, HTML)
- OpenClaw skill integration for fully autonomous scheduling

---

## 2. System Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                        User / OpenClaw                      │
│              CLI (video-forge) or REST API            │
└────────────────────────┬────────────────────────────────────┘
                         │
┌────────────────────────▼────────────────────────────────────┐
│                   VideoForge Backend                 │
│  FastAPI  ·  Typer CLI  ·  SQLite Job Store  ·  Scheduler   │
│                                                             │
│  Research Engine  →  Story Committee  →  Project Planner    │
│  Asset Manager  ·  Continuity Manager  ·  QC Checker        │
│  Audio Pipeline  ·  Report Generator  ·  Notifications      │
└────────────────────────┬────────────────────────────────────┘
                         │
          ┌──────────────┴──────────────┐
          │                             │
┌─────────▼──────────┐      ┌──────────▼──────────┐
│     ComfyUI        │      │   LLM Providers      │
│  (port 8188)       │      │  Anthropic / OpenAI  │
│  Still images      │      │  Google / Ollama     │
│  Video clips       │      └─────────────────────-┘
│  LoRA injection    │
└────────────────────┘
          │
┌─────────▼──────────┐
│   Next.js UI       │
│  (port 3000)       │
│  16 pages          │
└────────────────────┘
```

---

## 3. Prerequisites

| Requirement | Version | Notes |
|---|---|---|
| Python | 3.11+ | Required |
| Node.js | 18+ | Required for frontend |
| npm | 9+ | Bundled with Node.js |
| FFmpeg | Any recent | Required for audio/video muxing. Must be on `PATH`. |
| ComfyUI | Latest | Optional — only needed for actual GPU rendering. Can use mock mode without it. |
| Git | Any | For cloning the repo |

**API Keys (at least one LLM provider required for non-mock mode):**

| Key | Purpose | Required? |
|---|---|---|
| Anthropic | Best writer/critic models (Claude) | Recommended |
| OpenAI | Alternative LLM backend | Optional |
| Google | Alternative LLM backend (Gemini) | Optional |
| Tavily | Web research / trend enrichment | Recommended |
| News API | News trend source | Optional |
| YouTube Data API v3 | YouTube trend source | Optional |
| Reddit App credentials | Reddit trend source | Optional |

> **No API keys?** Set `ATF_MOCK_MODE=true` and everything runs locally with mock data — perfect for UI development and testing the pipeline end-to-end.

**FFmpeg installation:**

- **Windows**: Download from https://ffmpeg.org/download.html and add `bin/` to your PATH, or install via `winget install ffmpeg`
- **macOS**: `brew install ffmpeg`
- **Linux**: `sudo apt install ffmpeg`

---

## 4. First-Time Setup

### Step 1 — Clone the repository

```bash
git clone <repo-url>
cd VideoForge
```

### Step 2 — Backend: create a virtual environment and install

```bash
cd backend

# Create virtual environment
python -m venv .venv

# Activate it
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Windows CMD:
.venv\Scripts\activate.bat
# macOS / Linux:
source .venv/bin/activate

# Install the package with all AI provider extras
pip install -e ".[all-providers]"
```

If you only want specific providers (to keep the install lean), install selectively:

```bash
pip install -e ".[anthropic,tavily]"
```

Available extras: `anthropic`, `openai`, `google`, `ollama`, `tavily`, `all-providers`, `dev`

### Step 3 — Frontend: install Node dependencies

```bash
cd ../frontend
npm install
```

### Step 4 — Configure your environment

Copy the example environment file and fill in your keys:

```bash
# From the project root
cp .env.example .env
```

Then open `.env` in a text editor and fill in your API keys. The minimum viable setup for mock mode:

```env
ATF_MOCK_MODE=true
ATF_LOG_LEVEL=INFO
```

The minimum viable setup for real AI generation:

```env
ATF_MOCK_MODE=false
ATF_ANTHROPIC_API_KEY=sk-ant-...
ATF_TAVILY_API_KEY=tvly-...
```

### Step 5 — (Optional) Point to ComfyUI

If you have ComfyUI running locally, set:

```env
ATF_COMFYUI__HOST=127.0.0.1
ATF_COMFYUI__PORT=8188
```

Otherwise leave these at defaults — the app will detect ComfyUI as offline and skip rendering steps (or use mock rendering in mock mode).

### Step 6 — Verify the setup

```bash
# From backend/ (with venv active)
video-forge --help

# Quick smoke test with mock mode
video-forge --mock scan-trends --json
video-forge --mock generate-ideas --json
```

You should see JSON output with mock trend clusters and generated anime concept candidates.

---

## 5. Configuration Reference

### Environment Variables (`.env`)

All variables use the `ATF_` prefix. Nested config uses `__` as the delimiter.

| Variable | Default | Description |
|---|---|---|
| `ATF_MOCK_MODE` | `false` | Run entirely without GPU or API keys using mock data |
| `ATF_DRY_RUN` | `false` | Plan but do not execute expensive operations |
| `ATF_DEBUG` | `false` | Enable FastAPI debug mode |
| `ATF_LOG_LEVEL` | `INFO` | Log level: `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `ATF_HOST` | `127.0.0.1` | FastAPI bind host |
| `ATF_PORT` | `8000` | FastAPI bind port |
| `ATF_PERFORMANCE_PROFILE` | `balanced` | Generation profile (see [Performance Profiles](#13-performance-profiles)) |
| `ATF_ANTHROPIC_API_KEY` | — | Anthropic API key |
| `ATF_OPENAI_API_KEY` | — | OpenAI API key |
| `ATF_GOOGLE_API_KEY` | — | Google Gemini API key |
| `ATF_TAVILY_API_KEY` | — | Tavily web research API key |
| `ATF_NEWS_API_KEY` | — | NewsAPI.org key |
| `ATF_YOUTUBE_API_KEY` | — | YouTube Data API v3 key |
| `ATF_REDDIT_CLIENT_ID` | — | Reddit app client ID |
| `ATF_REDDIT_CLIENT_SECRET` | — | Reddit app client secret |
| `ATF_COMFYUI__HOST` | `127.0.0.1` | ComfyUI host |
| `ATF_COMFYUI__PORT` | `8188` | ComfyUI port |
| `ATF_COMFYUI__TIMEOUT_SECONDS` | `600` | Max seconds to wait for a render |
| `ATF_COMFYUI__WORKFLOW_DIR` | `workflows` | Directory containing workflow JSON templates |
| `ATF_STORAGE__DATA_DIR` | `data` | Database and metadata storage |
| `ATF_STORAGE__OUTPUT_DIR` | `output` | Final rendered outputs |
| `ATF_STORAGE__ASSETS_DIR` | `assets` | Character/style reference images |
| `ATF_STORAGE__LORA_DIR` | `loras` | LoRA file storage |
| `ATF_STORAGE__CACHE_DIR` | `cache` | Research cache |
| `ATF_STORAGE__DB_PATH` | `data/video_forge.db` | SQLite database path |
| `ATF_WEBHOOK_URLS` | — | Comma-separated webhook URLs for job event callbacks |
| `ATF_DAEMON_HEALTH_PORT` | `8010` | Port for daemon health check endpoint |
| `ATF_CORS_ORIGINS` | `["http://localhost:3000"]` | Allowed CORS origins (JSON array) |

### YAML Config File (`configs/default.yaml`)

For deeper control, edit `configs/default.yaml`. This controls:

- **LLM roles**: which model/provider handles writing, critiquing, judging, summarizing, planning, and metadata extraction
- **Research sources**: which trend sources to enable (`google_trends`, `news_api`, `youtube`, `reddit`)
- **ComfyUI**: timeout, poll interval, retry count
- **Continuity**: mode, keyframe refresh interval, drift threshold
- **Audio**: strategy (`separate_pipeline` or `native_audio_video`), default voice, subtitle format

To use a custom config file, set:

```env
ATF_CONFIG=configs/my_custom.yaml
```

---

## 6. Running the Application

### Backend API Server

The backend must be running for the UI and CLI to use the REST API.

```bash
cd backend
# Make sure your venv is active

# Development (mock mode, auto-reload on code changes)
ATF_MOCK_MODE=true uvicorn video_forge.app:create_app --factory --host 127.0.0.1 --port 8000 --reload

# Production (real API keys, no reload)
uvicorn video_forge.app:create_app --factory --host 127.0.0.1 --port 8000

# Windows PowerShell — set env var then run
$env:ATF_MOCK_MODE="true"
python -m uvicorn video_forge.app:create_app --factory --host 127.0.0.1 --port 8000 --reload
```

The API starts at **http://localhost:8000**. Interactive docs are available at:
- **http://localhost:8000/docs** — Swagger UI
- **http://localhost:8000/redoc** — ReDoc

Health check: `GET http://localhost:8000/api/health`

### Frontend Dev Server

```bash
cd frontend

# Development server (hot reload)
npm run dev
# Opens at http://localhost:3000

# Production build
npm run build
npm start
```

### Running Both Together (Recommended)

Open two terminal windows:

**Terminal 1 — Backend:**
```bash
cd backend
.venv\Scripts\Activate.ps1   # Windows
ATF_MOCK_MODE=true python -m uvicorn video_forge.app:create_app --factory --host 127.0.0.1 --port 8000 --reload
```

**Terminal 2 — Frontend:**
```bash
cd frontend
npm run dev
```

Then open **http://localhost:3000** in your browser.

---

## 7. CLI Reference

The `video-forge` CLI is the primary automation and OpenClaw integration interface. All commands output structured JSON when `--json` is passed and support `--mock` for testing without GPU or API keys.

### Global Flags

| Flag | Description |
|---|---|
| `--mock` | Use mock providers — no API keys or GPU required |
| `--json` | Output machine-readable JSON instead of formatted text |
| `--verbose` / `-v` | Enable DEBUG-level logging for detailed output |
| `--dry-run` | Plan but do not execute expensive or irreversible operations |

### Commands

#### Trend Research

```bash
# Scan all configured trend sources
video-forge scan-trends --json

# Scan specific sources and region
video-forge scan-trends --sources google_trends,reddit --region US --json

# Research a specific topic deeply
video-forge research-topic "cyberpunk aesthetic in anime" --json
video-forge research-topic "isekai power fantasy tropes" --depth 5 --json
```

#### Idea Generation

```bash
# Generate concepts from latest trend scan
video-forge generate-ideas --json

# Generate from top 10 trending topics
video-forge generate-ideas --from-trends top10 --num-concepts 5 --json

# User-supplied idea (skips trend research)
video-forge generate-ideas --user-idea "A story about a samurai AI protecting a dying city" --json

# Hybrid: user idea + trend enrichment
video-forge generate-ideas --user-idea "A mage academy story" --enrich-with-trends --json
```

#### Project Management

```bash
# Create a project from a concept ID (returned by generate-ideas)
video-forge create-project --idea CONCEPT_UUID --title "My Anime Short" --json

# Render a project through the full pipeline
video-forge render-project PROJECT_UUID --profile balanced --json

# Render with a specific performance profile
video-forge render-project PROJECT_UUID --profile low_vram --json
video-forge render-project PROJECT_UUID --profile overnight_max_quality --json
```

#### Job Management

```bash
# Check job status
video-forge status JOB_UUID --json

# Retry a failed job
video-forge retry JOB_UUID

# Resume a paused or partially-completed job
video-forge resume JOB_UUID

# Cancel a running job
video-forge cancel JOB_UUID
```

#### Overnight & Reporting

```bash
# Run the full overnight autonomous pipeline
video-forge nightly-run --config configs/nightly.yaml

# Dry-run to see what would happen without executing
video-forge nightly-run --mock --dry-run

# Get the morning report (today)
video-forge morning-report --json

# Get the morning report for a specific date
video-forge morning-report --date 2026-03-28 --json
```

#### Asset Management

```bash
# List all registered LoRAs
video-forge list-loras --json

# List all style packs
video-forge list-style-packs --json

# Kick off LoRA training from a dataset directory
video-forge train-lora datasets/my_character --name "my_char_v1" --steps 2000 --json
video-forge train-lora datasets/my_style --name "cel_shading_v1" --steps 1500 --json
```

### Exit Codes

| Code | Meaning |
|---|---|
| `0` | Success |
| `1` | Error (details in stderr or `--json` error field) |

### Verbose Logging

Use `--verbose` on any command to see full DEBUG output including LLM prompts, HTTP requests, and ComfyUI workflow progress:

```bash
video-forge --verbose scan-trends --mock --json
video-forge --verbose render-project PROJECT_UUID
```

---

## 8. UI Pages Guide

Open **http://localhost:3000** to access the full web UI.

| Page | URL | Purpose |
|---|---|---|
| **Dashboard** | `/` | System health, recent jobs, quick-action buttons, today's stats |
| **Trends** | `/trends` | Live trend scanner — scan sources, view clusters, scores, and topic graphs |
| **Research** | `/research` | Deep research on any topic — articles, summaries, entity extraction |
| **Ideas** | `/ideas` | Browse, filter, and compare AI-generated anime concept candidates with evaluation scores |
| **Story Lab** | `/story-lab` | Interactive story committee — run writer, critic, and judge passes on any concept |
| **Projects** | `/projects` | Browse all projects; view scene plans, shot plans, and rendered assets per project |
| **Jobs** | `/jobs` | Full job monitor — status, stage progress, logs, retry/cancel controls |
| **Characters** | `/characters` | Upload and manage character reference image packs |
| **Style Packs** | `/style-packs` | Upload and manage style reference image packs |
| **LoRAs** | `/loras` | Browse registered LoRAs, trigger training runs, view training logs |
| **Audio** | `/audio` | TTS generation, voice selection, subtitle preview, audio timeline |
| **Templates** | `/templates` | Browse and edit ComfyUI workflow templates for stills and video |
| **Automation** | `/automation` | Configure nightly run schedules, daemon mode, folder watcher, cron settings |
| **Reports** | `/reports` | Browse morning reports, render reports, research summaries, LoRA training reports |
| **Settings** | `/settings` | LLM provider config, performance profile, ComfyUI connection, storage paths |
| **OpenClaw** | `/openclaw` | OpenClaw connection status, skill commands reference, integration guide |

---

## 9. ComfyUI Integration

ComfyUI is the rendering backend for still image and video generation. The app wraps it behind a strong adapter layer — you never need to edit raw workflow JSON manually.

### Installing ComfyUI

```bash
git clone https://github.com/comfyanonymous/ComfyUI.git
cd ComfyUI
pip install -r requirements.txt

# Start ComfyUI
python main.py --listen 127.0.0.1 --port 8188
```

### Recommended Models

For anime still image generation, install at least one of:

- **NovelAI XL / AnyThingXL** — high-quality anime SDXL models
- **Pony Diffusion XL** — excellent for anime/illustration style
- **Illustrious XL** — anime-focused SDXL base

Place `.safetensors` model files in `ComfyUI/models/checkpoints/`.

For video generation (image-to-video):

- **WAN 2.1** — strong local video model (14B, needs 16 GB+ VRAM or offloading)
- **CogVideoX** — alternative video generation model

Place video model files in `ComfyUI/models/` (follow ComfyUI's model directory structure).

### Workflow Templates

The `workflows/` directory contains pre-built ComfyUI workflow JSON templates:

| Template | Purpose |
|---|---|
| `anime_still_basic.json` | Single anime still image from prompt |
| `anime_still_multi_candidate.json` | Multiple candidates for judge ranking |
| `anime_i2v_basic.json` | Image-to-video (balanced VRAM) |
| `anime_i2v_low_vram.json` | Image-to-video (low VRAM, offloading) |
| `continuity_refresh_keyframe.json` | Continuity keyframe refresh |
| `style_reference_render.json` | Style-conditioned rendering |
| `lora_stack_render.json` | Multi-LoRA stacked rendering |
| `audio_mux_finalize.json` | Audio/video muxing workflow |
| `final_report_assets.json` | Report thumbnail/asset generation |

The app maps high-level settings (model name, LoRA list, reference images, resolution, steps) into these templates automatically.

### Verifying ComfyUI Connection

```bash
# From backend/ with venv active
video-forge --mock scan-trends --json
# Check the API health endpoint
curl http://localhost:8000/api/generation/comfyui/health
```

---

## 10. LoRA & Asset Management

### Character Reference Packs

1. Go to **Characters** page (`/characters`) in the UI
2. Upload reference images for a character (front, side, expressions, costumes)
3. Tag each image with costume, pose angle, expression, hairstyle, props
4. The character pack is automatically available in the shot planner and ComfyUI adapter

Via API:
```bash
curl -X POST http://localhost:8000/api/assets/characters/ \
  -F "name=Sakura" \
  -F "files=@ref1.png" \
  -F "files=@ref2.png"
```

### Style Reference Packs

1. Go to **Style Packs** page (`/style-packs`)
2. Upload 3–10 images that define the target art style
3. Name the pack and add descriptors (e.g., "cel-shaded", "watercolor", "80s retro anime")
4. The style pack is selectable per-project or per-shot

### External LoRAs

Drop `.safetensors` LoRA files into the `loras/` directory (configurable via `ATF_STORAGE__LORA_DIR`). The app scans this folder on startup and when you run:

```bash
video-forge list-loras --json
```

Metadata is read from a sidecar `.json` file with the same name as the LoRA if present:

```json
{
  "trigger_word": "sakura_chan",
  "base_model": "sdxl",
  "strength_default": 0.8,
  "description": "Character LoRA for Sakura"
}
```

### Training a LoRA

Requires kohya-ss to be installed. The app wraps the training subprocess:

```bash
# Prepare a dataset directory with images and optional captions
# Structure: datasets/my_character/image/

video-forge train-lora datasets/my_character \
  --name "my_char_v1" \
  --steps 2000 \
  --json
```

Training progress is tracked as a job in the job system and visible in the **Jobs** and **LoRAs** pages.

---

## 11. OpenClaw Integration

OpenClaw can autonomously control VideoForge through the CLI or REST API.

### Registering the Skill

The skill definition lives at `openclaw/video-forge/SKILL.md`. Register it in OpenClaw by copying or symlinking it to your OpenClaw skills directory:

```bash
# Example — adjust path to your OpenClaw installation
cp -r openclaw/video-forge/ ~/.openclaw/skills/
```

Once registered, OpenClaw can say things like:

> "Scan trends and generate 5 anime concepts, then create a project from the top-ranked one and start rendering overnight."

And it will chain the correct CLI commands automatically.

### REST API for OpenClaw

If you prefer the OpenClaw integration to call the REST API directly:

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/health` | GET | Health check |
| `/api/trends/scan` | POST | Trigger trend scan |
| `/api/research/topic` | POST | Deep research on a topic |
| `/api/ideas/` | GET/POST | List or generate ideas |
| `/api/projects/` | GET/POST | List or create projects |
| `/api/jobs/` | GET | List all jobs |
| `/api/jobs/{id}` | GET | Get job status |
| `/api/jobs/{id}/retry` | POST | Retry a failed job |
| `/api/jobs/{id}/cancel` | POST | Cancel a job |
| `/api/generation/comfyui/health` | GET | Check ComfyUI status |
| `/api/reports/morning` | GET | Get morning report |

Full interactive API docs: **http://localhost:8000/docs**

### Webhook Notifications

Set `ATF_WEBHOOK_URLS` to receive job event callbacks:

```env
ATF_WEBHOOK_URLS=https://your-openclaw-webhook/hook
```

Events sent: `job_started`, `job_completed`, `job_failed`, `job_cancelled`, `stage_completed`

---

## 12. Overnight Autonomous Mode

### Configure the Nightly Run

Edit `configs/nightly.yaml`:

```yaml
# Example nightly config
performance_profile: overnight_max_quality
num_concepts: 5
auto_select_concept: true
render_top_n: 1
notify_on_complete: true
morning_report: true
```

### Run Manually

```bash
video-forge nightly-run --config configs/nightly.yaml
```

### Schedule with Cron (Linux/macOS)

```bash
# Add to crontab — runs at 11 PM every night
0 23 * * * cd /path/to/VidGen/backend && .venv/bin/video-forge nightly-run --config configs/nightly.yaml >> data/logs/nightly.log 2>&1
```

### Schedule with Task Scheduler (Windows)

Create a scheduled task that runs:
```
Program: C:\path\to\VidGen\backend\.venv\Scripts\video-forge.exe
Arguments: nightly-run --config configs/nightly.yaml
Start in: C:\path\to\VidGen\backend
```

### Daemon Mode with Folder Watcher

The daemon watches a drop folder for `.yaml` job files and executes them automatically:

```bash
video-forge daemon --watch-dir data/incoming --health-port 8010
```

Drop a job YAML into `data/incoming/` and it will be picked up and executed automatically.

### Morning Report

After an overnight run, get the morning report:

```bash
video-forge morning-report --json
```

Or view it in the UI at **http://localhost:3000/reports**.

---

## 13. Performance Profiles

Select via `ATF_PERFORMANCE_PROFILE` or `--profile` flag on render commands.

| Profile | VRAM Use | Quality | Speed | Use Case |
|---|---|---|---|---|
| `low_vram` | ~6 GB | Good | Slow | 8–12 GB GPU cards, offloading enabled |
| `balanced` | ~10 GB | Very Good | Medium | 12–16 GB GPU (default for RTX 4070/5080) |
| `quality` | ~14 GB | Excellent | Slow | 16 GB GPU, daytime supervised runs |
| `overnight_max_quality` | ~15 GB | Best | Slowest | Unattended overnight, 16 GB GPU |
| `remote_assisted` | Minimal local | Best | Depends | Offloads heavy generation to a remote backend |

Profile configs live in `configs/profiles/`. You can edit them to tune steps, CFG scale, resolution, and sampler settings per profile.

---

## 14. Troubleshooting

### Backend won't start — port already in use

```bash
# Find what's on port 8000
netstat -ano | findstr :8000   # Windows
lsof -i :8000                  # macOS/Linux

# Run on a different port
python -m uvicorn video_forge.app:create_app --factory --port 8001
```

Update the frontend API base URL in `frontend/src/lib/api.ts` if you change the backend port.

### "Module not found" or import errors

Make sure you activated the virtual environment and installed with the editable flag:

```bash
cd backend
.venv\Scripts\Activate.ps1   # Windows
pip install -e ".[all-providers]"
```

### ComfyUI not connecting

1. Make sure ComfyUI is running: `python main.py --listen 127.0.0.1 --port 8188`
2. Check the health endpoint: `curl http://localhost:8000/api/generation/comfyui/health`
3. Verify `ATF_COMFYUI__HOST` and `ATF_COMFYUI__PORT` match your ComfyUI config
4. If ComfyUI is on another machine, set the host to the remote IP

### API key errors

The app logs which provider is being used. Enable verbose logging to see exactly which call failed:

```bash
video-forge --verbose generate-ideas --json
```

Check that the relevant key is set in `.env` and that the `.env` file is in the `backend/` directory (or set `ATF_CONFIG` to point to your config).

### Frontend shows "Cannot connect to API"

1. Make sure the backend is running on port 8000
2. Check CORS — the frontend origin (`http://localhost:3000`) must be in `ATF_CORS_ORIGINS`
3. Check `frontend/src/lib/api.ts` for the `BASE_URL` constant

### FFmpeg not found

Make sure FFmpeg is installed and on your `PATH`:

```bash
ffmpeg -version
```

If not found, install it and restart your terminal.

### Enabling Verbose Logging

Via CLI flag:
```bash
video-forge --verbose <any-command>
```

Via environment variable:
```env
ATF_LOG_LEVEL=DEBUG
```

Logs are also written to `data/logs/video_forge.log` (created automatically).

### Database issues

The SQLite database is created automatically at `data/video_forge.db` on first run. If it becomes corrupted:

```bash
# Back it up first
cp data/video_forge.db data/video_forge.db.bak

# Delete it and restart the backend — tables are recreated automatically
rm data/video_forge.db
```

---

## 15. Project Structure

```
VidGen/
├── backend/                        # Python backend
│   ├── src/video_forge/
│   │   ├── api/                    # FastAPI routes
│   │   │   └── routes/             # trends, research, ideas, projects, jobs, assets, generation, reports, settings
│   │   ├── assets/                 # Character, style, LoRA managers + LoRA trainer
│   │   ├── comfyui/                # ComfyUI adapter + workflow manager
│   │   ├── continuity/             # Continuity manager, drift detector, state tracker
│   │   ├── core/                   # Schemas (Pydantic), ORM models (SQLAlchemy), enums
│   │   ├── generation/             # Audio (TTS, muxer), image, video generators
│   │   ├── jobs/                   # Job manager, executor, scheduler, stage handlers
│   │   ├── notifications/          # Webhook + file-based notifications
│   │   ├── planning/               # Project, scene, shot, prompt, arc planners, series memory
│   │   ├── providers/              # LLM registry (Anthropic/OpenAI/Google/Ollama/Mock)
│   │   │                           # Search registry (Tavily/Local/Mock)
│   │   ├── qc/                     # Quality checker (image, video, audio validation)
│   │   ├── reports/                # Report generator (morning, research, render, LoRA)
│   │   ├── research/               # Research engine, trend sources, topic graph, entity extractor
│   │   ├── story/                  # Story committee (Writer, Critic, Judges, Selector)
│   │   ├── app.py                  # FastAPI application factory
│   │   ├── cli.py                  # Typer CLI entry point
│   │   ├── config.py               # Pydantic settings + YAML loader
│   │   ├── daemon.py               # Daemon runner + folder watcher
│   │   ├── database.py             # SQLAlchemy async engine + session factory
│   │   └── logging_config.py       # Centralized logging setup
│   ├── pyproject.toml              # Package config + dependencies
│   └── tests/                      # Pytest test suite
│
├── frontend/                       # Next.js 15 frontend
│   └── src/
│       ├── app/                    # 16 page routes (App Router)
│       ├── components/             # Shared UI components (shadcn/ui based)
│       └── lib/                    # API client, utilities, centralized types
│
├── workflows/                      # ComfyUI workflow JSON templates
│   ├── anime_still_basic.json
│   ├── anime_still_multi_candidate.json
│   ├── anime_i2v_basic.json
│   ├── anime_i2v_low_vram.json
│   └── ...
│
├── configs/                        # YAML configuration
│   ├── default.yaml                # Main config (LLM roles, research, ComfyUI, audio)
│   ├── nightly.yaml                # Overnight pipeline config
│   └── profiles/                   # Performance profile overrides
│
├── openclaw/                       # OpenClaw integration
│   └── video-forge/
│       └── SKILL.md                # Skill definition for OpenClaw
│
└── .env.example                    # Environment variable template
```

---

## Quick Reference Card

```bash
# ── Start the app ──────────────────────────────────────────
cd backend && ATF_MOCK_MODE=true python -m uvicorn video_forge.app:create_app --factory --port 8000 --reload
cd frontend && npm run dev

# ── Test everything with mock data ─────────────────────────
video-forge --mock --verbose scan-trends --json
video-forge --mock generate-ideas --json
video-forge --mock morning-report --json

# ── Real production run ─────────────────────────────────────
video-forge scan-trends --json
video-forge generate-ideas --from-trends top10 --json
video-forge create-project --idea <UUID> --json
video-forge render-project <UUID> --profile balanced --json

# ── Overnight pipeline ──────────────────────────────────────
video-forge nightly-run --config configs/nightly.yaml

# ── Debug any issue ─────────────────────────────────────────
video-forge --verbose <any-command>
# or set ATF_LOG_LEVEL=DEBUG in .env

# ── API docs ───────────────────────────────────────────────
# http://localhost:8000/docs
# http://localhost:3000
```
