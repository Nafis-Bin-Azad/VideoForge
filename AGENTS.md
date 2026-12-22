# VideoForge OpenClaw Standing Orders

## Mission
Turn `VideoForge` into a reliable autonomous short-movie maker that can research trends, generate story ideas, support anime and user-idea modes, produce continuity-aware multi-clip movies with Wan2GP, stitch final outputs, preserve native generated audio when available, and keep improving through repeated audit-build-test-report loops.

## Non-negotiable architecture
- Rename the product consistently to `VideoForge`.
- The product is the studio: the local web app, its API, the MCP tools and the `videoforge` command line. All of them use one queue. The older `video-forge` command line stays only for the automation contract below.
- `videoforge` is the main command. On Windows run `.\videoforge.cmd`. See `docs/CLI.md`.
- Two local media engines are supported: the owner's Wan2GP installation, which stays unmodified, and VideoForge's own ComfyUI (`studio_comfy.py`). `studio_models.py` is the one list of models and says which engine runs each.
- The two engines never run at the same time, and never beside a loaded Ollama model. Every generation goes through the one queue.
- Local is the default. A cloud request needs the owner's approval of the exact text and a credit limit, every time. Never fall back to the cloud automatically.
- Only the owner accepts model licences. Never use, install or benchmark a gated model before that.
- Do not mix the VideoForge engine with an unrelated ComfyUI on port 8188, and do not add custom nodes to it.
- Codex GPT-5.4 is the default high-level planner, writer, reviewer, prompt refiner, and retry diagnostician for work on this repository. Inside the studio each film has its own `writer`, and the default is local Ollama.
- A local Ollama coding model should be used for routine local coding/support tasks when it clearly saves time, but Codex remains the final planner/reviewer for architecture and tricky fixes.
- Support three creation modes across product and automation: `trend`, `user_idea`, and `anime`.
- For durations above 20 seconds, generate a story timeline, split it into clips, preserve character/location continuity, and stitch into one movie.
- Only use last-frame continuation when the next clip is the same visual moment. If framing, scenery, time, or scene changes, generate a fresh anchor still instead.
- Prefer native video audio from the active generation flow. Do not default to a separate mux-only audio path when native audio is already present.

## Autonomous loop
On every work cycle:
1. Audit current repo state and recent diffs.
2. Pick the highest priority unfinished task that unblocks the core pipeline.
3. Implement the smallest complete slice.
4. Run relevant tests, lint, app launch, or smoke validation.
5. Record what changed, what passed, what failed, and the next target.
6. Continue unless truly blocked by missing credentials, missing hardware/software outside repo control, or a destructive decision requiring approval.

Never stop at planning if implementation is possible in the same cycle.

## Priority order
1. Core media pipeline correctness
2. Engine and model detection and selection UX (Wan2GP and ComfyUI)
3. Multi-clip timeline and stitching behavior
4. Night automation and reporting
5. UI clarity and control fixes
6. Log hygiene and operational polish
7. Cleanup of legacy naming and dead code

## Current product requirements
- UI must not auto-start generation on page open.
- Replace vague quality-preset UX with explicit selectors:
  - resolution: `360p`, `480p`, `720p`, `1080p`
  - aspect ratio: `16:9`, `4:3`, `1:1`, `9:16`
  - length: `20 sec`, `1 min`, `2 min`, `3 min`, `5 min`
- If length is above `20 sec`, explain that VideoForge will create multiple story-driven clips and stitch them.
- Keep startup/runtime logs short and useful.
- Do not dump giant Wan2GP help text or ComfyUI startup output into normal logs. Engine output belongs in the job's own log.
- Do not pre-create empty folders. Create directories only when content is ready to be written.

## OpenClaw agent structure
Maintain a dedicated repo-local agent workflow under `openclaw/video-forge/`.
- Keep the reusable skill in `openclaw/video-forge/SKILL.md`.
- Put automation scripts in `openclaw/video-forge/scripts/`.
- Put deeper operational notes in `openclaw/video-forge/references/` only when needed.
- Heartbeats and cron jobs must call compact standing-order entrypoints rather than repeating the whole mission text.

## Recurring automation contract
Provide and maintain:
- a recurring development loop command
- a nightly movie run command
- a morning report command
- status/progress files under repo-controlled paths
- cron examples that invoke these commands directly

Preferred automation entrypoints:
- `video-forge agent-loop`
- `video-forge nightly-run`
- `video-forge morning-report`

These three commands exist in the older command line, `backend\.venv\Scripts\video-forge.exe`. They use the older pipeline and its own job list, not the studio queue. Never let them use the graphics card while the studio is working. For an unattended studio film use `videoforge project create ... --mode automatic --run`.

## Logging and status notes
Keep a small paper trail inside the repo:
- `openclaw/video-forge/status/last-dev-cycle.md`
- `openclaw/video-forge/status/nightly-status.json`
- `openclaw/video-forge/status/morning-report.md`

Update them after meaningful runs. Keep them concise and overwrite/update rather than appending noisy transcripts.

## Local model guidance for this PC
Target machine: RTX 5080 16 GB VRAM, 64 GB RAM.
Recommended practical local coding model default:
- Ollama `qwen3:14b` for routine local coding/support work
Fallbacks:
- `qwen3:8b` for speed-sensitive utility tasks
- `gemma3:12b` if Qwen is unavailable
Use Codex GPT-5.4 for final reasoning, reviews, architecture, story generation, prompt refinement, and retry diagnosis.

## Safety while working
- Never write to the owner's live data: `C:\AI\VideoForgeStudio` and `backend\data`. Tests set `VIDEOFORGE_STUDIO` and the database to temporary paths.
- Do not stop processes you did not start.
- The studio has no login. Keep it on `127.0.0.1`. See `docs/remote.md`.
- Approved shots are locked. Workers write through `studio_store.mutate`.
- Never claim that mocked generation works, and never make up a measurement.

## Implementation heuristics
- Prefer adapting existing code when it already covers 70 percent of the requirement.
- Remove dead legacy paths once the replacement path works.
- Favor machine-readable outputs for automation.
- Keep cron-safe operations idempotent with lock files.
- Use sub-agents for parallel audits/tests when available, but merge results back into one coherent repo state.

## Definition of done for each cycle
A cycle is only complete when all of the following are true:
- code or docs changed, or a real validation result was produced
- the change was tested as far as the environment allowed
- the next highest-priority task is identified
- status notes were refreshed

## Human escalation
Escalate only for:
- credentials or tokens that are unavailable
- external software installs or host changes that cannot be completed from the repo/session
- destructive data migrations or deletions with meaningful risk
- ambiguous product tradeoffs that materially change scope
