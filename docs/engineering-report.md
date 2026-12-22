# Engineering report

State on 22 December 2026, branch `feature/unified-studio`. Every number here was measured on one PC unless it is marked as an estimate.

**Result.** One app now covers the whole route from topic to finished 1080p film, on this computer. Two short films were made from start to end. A 250-shot project was edited, paused, resumed, exported and imported. **A real 10 to 15 minute film with 250 different drawings has not been made yet.**

## Design

| Decision | Reason |
| --- | --- |
| Extend this repository. VideoForge2 projects are [imported](migration.md) and that repository is untouched. | One app, no lost work |
| A film is one versioned document. Every save checks the revision. | Undo, history, and safe editing while a job runs |
| One queue with one worker | The graphics card can hold one large model at a time |
| Each finished picture, line and clip is saved at once | Pause, cancel or a crash loses at most the current item |
| Wan2GP runs as a separate batch program | It stays unmodified, and loading the model once serves many pictures |
| Characters keep one reference picture | It is given to the picture model for every drawing |
| FFmpeg makes the film from frame counts | Sound and pictures stay together over a long film |
| UI, command line and MCP use the same local API | An assistant follows the same rules as a person |

The main modules are in `backend/src/video_forge`: `studio_store` (document), `studio_jobs` (queue), `studio_providers` (models), `studio_stage` (coded animation), `studio_render` and `studio_package` (film and files), `studio_script`, `studio_research` and `studio_writers` (text), `studio_cloud` (Higgsfield approvals). The interface is in `frontend/src/app/studio`.

## Models

| Use | Model | Why |
| --- | --- | --- |
| Pictures | FLUX.2 Klein 4B int8 | Apache-2.0, accepts reference pictures, fast |
| Pictures without a reference | Z-Image Turbo | Apache-2.0, was already installed |
| Clips | LTX-2.3 22B, Q4 | Was already installed and fits in 16 GB |
| Voice | Kokoro-82M | Apache-2.0, runs on the processor, gives word times |
| Text and picture checks | qwen3.5:9b in Ollama | Was already installed |

FLUX.2 dev and Klein 9B were rejected because their licences are non-commercial. LTX-2.3 has a revenue limit of USD 10 million and requires disclosure of AI-made video. The export writes that notice into `description.txt`.

**Downloads.** Klein 4B (3.79 GiB) and four small Qwen3 tokenizer files were added to the existing Wan2GP folder. Nothing else was downloaded as a model, copied or deleted. Details are in `C:\AI\VideoForgeStudio\inventory\audit.md`.

## Measurements

RTX 5080 with 16 GB, driver 621.47, 64 GB of memory, Windows 11.

### Generation

| Task | Time |
| --- | --- |
| Klein picture, 1344x768, no reference | 4.4 s |
| Klein picture, one reference | 7.3 s |
| Klein picture, two references | 10.4 s |
| First picture of a batch, including loading | 28 to 59 s |
| LTX clip, 768x448, 161 frames, model already loaded | 43 s |
| LTX clip of about 5 s, including loading | 97 to 145 s |
| Coded animation, 4 s at 1080p | 4 to 5 s |
| Checking one picture, Ollama on the processor | 15 to 50 s |

### Two finished films

| | Film 1 | Film 2 |
| --- | --- | --- |
| Topic | Why did humans start cooking food? | Who cooked the first dinner? |
| Script | Local model with online research | Written by Claude from two papers, entered with the agent tools |
| Length and shots | 54 s, 14 shots | 52 s, 14 shots |
| First complete version | 23 min | about 12 min |
| Later corrections | None | Two rounds, about 5 min of computer time |
| Loudness and peak | -15.9 LUFS, -2.0 dBFS | -15.4 LUFS, -1.9 dBFS |

Film 2 is the better example. Film 1 has weak facts from the local writer, strangers in two pictures, and one clip that freezes for its last 1.3 seconds. The code that caused the freeze and the strangers has since been corrected.

### Long projects

| Test | Result |
| --- | --- |
| 250 shots, 15.5 min: save, open, edit during a render | 0.56 s, 0.02 s, 0.27 s |
| Pause during the preview | Stopped after 0.6 s, then resumed to the end |
| Preview and 1080p export of those 250 shots | About 28 s and 42 s |
| Project zip: make, then import | 667 MB, 2.8 s and 3.2 s, nothing missing |
| 300 shots, 7.8 min: 540p preview and 1080p export | 48 s, 94 to 111 s |
| Sound against picture in that film | At most 0.10 ms off. 269 of 269 cuts on the exact frame. |
| Selecting a shot in the interface with 300 shots | 0.15 s |

The 250-shot project repeats the 14 shots of film 2, so its render times are lower than a film with 250 different drawings would need.

### Estimate for a 250-shot film

This is a calculation, not a test. Drawing takes about 35 minutes at 8 seconds each. Writing took 443 s for 24 shots with Ollama on the processor, which suggests about 55 minutes for 250. Checking every picture would add 1 to 3.5 hours at the same speed. Claude or Codex as writer, or Ollama on the graphics card, should shorten this a lot. Neither has been measured here.

## Checks

- 146 backend tests, 7 launcher tests and 89 interface tests pass, and TypeScript reports no errors.
- An MCP client connected, listed 50 tools, and read and edited the 250-shot project. Edits to a locked shot, an unknown shot and an unsafe project name were refused.
- A code review of all changes confirmed 40 findings. All 40 were corrected.
- An upgrade of a copy of the live database worked.

The tests replace the models with stand-ins. Evidence that the real models work comes from the two films and the measurements above.

## Found while making the films

| Problem | Correction |
| --- | --- |
| Clips longer than 129 frames were attached half finished | The last file from Wan2GP is used once the task has ended |
| Strangers appeared in pictures of objects | The style text no longer mentions people for those shots. All 14 new drawings that were looked at had no people. |
| One character was drawn twice | The text now asks for one person. 9 of 9 new drawings showed one. |
| The picture check missed strangers | It now counts people. On five such pictures it caught four, compared with one before. It raised no false alarm on three good ones. |

These are small samples from one style.

## Known limits

**Not tested**

- Higgsfield with a real account. No credits were spent and it is not signed in.
- Claude Code and Codex as writers inside a production. The connection is tested with stand-ins only.
- The new version on the installed studio (ports 3000 and 8003). All work ran on separate test ports.
- Opening `timeline.otio` in DaVinci Resolve or another editor
- A whole film at 1440p or 2160p
- Sound quality by ear. Loudness, peaks and timing were measured.

**Weaknesses**

- The local writer makes factual mistakes. Read every script before publishing.
- The picture check misses some errors. Look at the pictures yourself.
- The picture model is poor at small, unusual objects. The opening shot of film 2 needed three descriptions.
- Clothing colours vary slightly between drawings. Two characters in one picture work, more are unreliable.
- Faces can distort for a moment in AI clips.
- Muse and ChatGPT on the web have no direct connection. They use the handoff file.
- The older pages under **Earlier tools** were kept and not improved.
- Python style checks still report long lines.

**Ollama on this PC runs on the processor.** An update on 17 December stopped while it was installing the graphics card files. Installing Ollama again from its website should repair it. This was not changed during the work.

## Next steps

1. Reinstall Ollama and measure writing and checking again.
2. Install this version with `Repair_VideoForge.ps1 -Rebuild` and make one test film from the interface.
3. Make a 3-minute film before the first full one.
