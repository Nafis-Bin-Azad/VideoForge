---
name: videoforge
description: Operate and improve the VideoForge repo as an autonomous OpenClaw software agent. Use when auditing the VideoForge codebase, running its standing-order dev loop, maintaining nightly trend-to-movie automation, updating repo-local agent scaffolding, or validating Wan2GP/Codex/Ollama integration for VideoForge.
---

# VideoForge

Use this skill for work inside the `VideoForge` project.

## Read first
- Read `AGENTS.md` at the repo root before acting.
- Check repo status and recent diffs first.
- Prefer the repo's own CLI entrypoints over ad hoc shell glue when they exist.

## Main loop
1. Audit current state.
2. Pick the highest-priority unfinished core-pipeline task.
3. Implement a small complete slice.
4. Run targeted validation.
5. Update repo status notes.
6. Continue unless blocked.

## Core priorities
- Wan2GP-first media pipeline
- Codex GPT-5.4 for planning/review/story/prompt/retry reasoning
- local Ollama coding support model for routine tasks
- multi-clip timeline generation and continuity rules
- overnight trend scan to story to movie to morning report
- clean UI controls and low-noise logs

## Expected commands
Prefer these entrypoints when available:
- `video-forge agent-loop`
- `video-forge nightly-run --config configs/nightly.yaml`
- `video-forge morning-report --json`
- `video-forge create-scene --help`

## Validation checklist
After changes, run only what is relevant:
- backend tests or CLI smoke checks
- frontend tests/build for touched UI
- local app startup health checks when touching runtime wiring
- verify logs stay concise and legacy ComfyUI noise is absent

## Notes
- Do not duplicate the whole mission text into cron jobs.
- Keep status artifacts concise under `openclaw/video-forge/status/`.
- Create directories only when content exists.
