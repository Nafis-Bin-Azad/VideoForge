---
name: videoforge
description: Operate and improve the VideoForge repo as an autonomous OpenClaw software agent. Use when auditing the codebase, running the standing-order dev loop, maintaining nightly automation, updating agent documentation, or validating the studio with its Wan2GP, ComfyUI and Ollama integration.
---

# VideoForge

Use this skill for work inside the `VideoForge` project. To make films with the finished studio, use [skills/videoforge](../../skills/videoforge/SKILL.md) instead.

## Read first
- Read [AGENTS.md](../../AGENTS.md) at the repo root before acting.
- Check repo status and recent diffs first.
- Read the [engineering report](../../docs/engineering-report.md) for design and known limits.

## What the product is
- The studio: a local web app, an API, the `videoforge` command line and MCP tools. All share one queue.
- Two local engines: the owner's Wan2GP, and VideoForge's own ComfyUI. They never run at the same time. See [Models](../../docs/models.md).
- The code is in `backend/src/video_forge/studio_*.py` and `frontend/src/app/studio`.
- The `video-forge` command, with a hyphen, is the first VideoForge. It is kept for the automation below.

## Main loop
1. Audit current state.
2. Pick the highest-priority unfinished core-pipeline task.
3. Implement a small complete slice.
4. Run targeted validation.
5. Update repo status notes.
6. Continue unless blocked.

## Commands
Run these from the repo root in PowerShell.

| Need | Command |
| --- | --- |
| Health of the running studio | `.\videoforge.cmd --json doctor` |
| Make a film without stops | `.\videoforge.cmd --json project create --title "..." --minutes 1 --online-research --mode automatic --run` |
| Queue | `.\videoforge.cmd --json jobs list --status active` |
| Dev loop checkpoint | `backend\.venv\Scripts\video-forge.exe agent-loop` |
| Nightly run of the older pipeline | `backend\.venv\Scripts\video-forge.exe nightly-run --config configs/nightly.yaml` |
| Morning report | `backend\.venv\Scripts\video-forge.exe morning-report --json` |

The older nightly run has its own jobs. Its results do not appear in the studio, and the two do not know about each other. Never run it while the studio uses the graphics card.

## Validation checklist
After changes, run only what is relevant:
- Backend: `backend\.venv\Scripts\python.exe -m pytest -q backend/tests/<file>`
- Frontend: `npm test` and `npm run build` in `frontend`
- Startup: `.\Check_VideoForge.ps1`
- Tests need their own temporary studio folder and database. Never touch `C:\AI\VideoForgeStudio` or `backend\data`.
- A mocked generation is not proof that a model works. Never report a made-up measurement.

## Limits
- Cloud requests, model licences and accounts belong to the owner.
- Do not start or stop processes you did not start.
- Do not change the owner's Wan2GP installation.

## Notes
- Do not duplicate the whole mission text into cron jobs. See the [examples](references/cron-example.txt).
- Keep status notes short under `openclaw/video-forge/status/`.
- Create directories only when content exists.
