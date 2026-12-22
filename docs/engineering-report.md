# Engineering report

State on 22 December 2026, branch `feature/unified-studio`. Every number was measured on one PC (RTX 5080 with 16 GB, i9-14900K, 64 GB of memory, Windows 11) unless it is marked as an estimate.

**Result.** VideoForge goes from a topic to a finished 1080p film on this computer. All 13 local models did real work on this card. A 67-second film was made with it and inspected, a 41-second film was made from one instruction without further help, and a 14-minute test film with 160 different drawings was finished although its server was killed halfway. **A complete 10 to 15 minute episode with a good script has not been made yet.**

## Design

| Decision | Reason |
| --- | --- |
| Extend this repository. VideoForge2 projects are [imported](migration.md) and that repository is untouched. | One app, no lost work |
| A film is one versioned document. Every save checks the revision. | Undo, history, and safe editing while a job runs |
| One queue with one worker, for both engines and Ollama | The card can hold one large model at a time |
| Each finished picture, line and clip is saved at once | Pause, cancel or a crash loses at most the current item |
| Two engines: the existing Wan2GP, unmodified, and VideoForge's own ComfyUI | FLUX 3, LTX 2.5 and MiniMax H3 run in ComfyUI and not in this Wan2GP |
| Engines belong to the studio's process | Windows ends them when the studio dies, also after a crash |
| One list of models for the interface, the command line, the API and MCP | A choice for the film or one shot always beats the automatic choice |
| Weights are read where they already are | No large file is stored twice |
| FFmpeg makes the film from frame counts | Sound and pictures stay together over a long film |

The modules are in `backend/src/video_forge`: `studio_store` (document), `studio_jobs` (queue), `studio_models` and `studio_catalog` (model list, downloads, speed tests), `studio_providers` and `studio_comfy` (engines), `studio_script`, `studio_research` and `studio_writers` (text), `studio_assist` (picture check), `studio_stage` (coded animation), `studio_render` and `studio_package` (film and files), `studio_publish` (YouTube page, thumbnails, bibles) and `studio_cli`. The interface is in `frontend/src/app/studio`.

## Models

Times, memory and temperatures of every model are in [Models and engines](models.md#times-on-this-computer). The choices they led to:

| Use | Default | Why |
| --- | --- | --- |
| Pictures | FLUX 3 Image Klein after its licence is accepted, otherwise FLUX.2 Klein 4B | Same speed, 3.1 s. FLUX 3 kept characters and followed prompts better in the films here. |
| Clips | LTX 2.5 | Faster and larger than LTX-2.3, which also filled 64 of 64 GB of PC memory |
| Voice | Kokoro | 1.4 s for a 7.5 s line. Qwen3-TTS needs 59 s. |
| Music | ACE-Step 1.5 | 3.6 s for 30 s of music |
| Writing | `qwen3:14b` in Ollama | `gemma4:26b` took over 110 s for a single answer |
| Checking pictures | `gemma4:26b` in Ollama | It found faults that the smaller model let pass |

MiniMax H3 runs on this card, at 58 s for 107 frames, but its licence excludes several countries. It is never chosen automatically.

## The film "Who taught the first humans to talk?"

Made with the `videoforge` command line only. Script and picture descriptions were written by Claude and are in [examples/who-taught-us-to-talk.json](../examples/who-taught-us-to-talk.json).

| | |
| --- | --- |
| Picture and sound | 67.3 s, 1920x1080, 24 fps, H.264 and AAC, -15.6 LUFS, peak -1.9 dBFS |
| Content | 17 different drawings, three recurring characters, 3 AI clips, camera moves, narration, effects, music, captions |
| Checks | No black, frozen or silent part. All drawings and clips were looked at. **Nobody has listened to it yet.** |

| Step | Time |
| --- | --- |
| Narration and character sheets, including loading | 2 min |
| 17 pictures | 2 min 3 s |
| Picture check, older version | 1 min |
| Three clips | 1 min 27 s |
| Sound, music, preview, page text, thumbnails and export | 2 min 34 s |
| **Computer time for a complete first version** | **about 9 min** |
| Redrawing five pictures and one clip after inspection | about 4 min |

Peaks: 15.7 GB on the card and 34.4 GB of PC memory, both while making clips. The hottest moment was 71 °C.

## One instruction, no help

`project create "Why did ancient people fear the night?" --mode automatic --run` with online research, the local writer and 12 shots.

| Run | Result |
| --- | --- |
| 1 | Stopped. The research step rejected every paper because none answered the whole question. |
| 2, after correction | Finished in 15 min 22 s. No recurring character, daylight in night scenes, no clip. |
| 3, after more corrections and with the Drawn Origins format | Finished in about 14 min. The same character in every shot, one AI clip, coded scenes, sources, page text and three thumbnails. |

**The local writer is the weakest part.** The script of run 3 makes sense but barely answers its question, and mentions moths and rabbits because the papers did. Let Claude or Codex write real episodes through [MCP](agents.md) or the handoff file, and use the local writer for drafts.

## Stress test

One film with 160 scheduled shots, real narration and 160 different FLUX 3 drawings. The lines are simple made-up sentences, so this tests the machinery and not the story.

| Test | Result |
| --- | --- |
| Waiting behind another film in the queue | Started by itself when that film was done |
| 160 narration lines | 3 min 36 s |
| 160 drawings, 1344x768 | 10 min, 3.8 s each, including loading twice |
| Server killed after 40 drawings | Engine ended with it in 0.1 s. Database intact, 40 drawings and 160 recordings kept, job paused. |
| Resumed | Drew only the missing 120. The first 40 files were not touched. |
| Editing and locking shots while it was drawing | Saved in 0.9 s, kept by the running job |
| Music, preview, page, thumbnails, 1080p export | 3 min 33 s |
| **All work together** | **about 17 min for a film of 14 min 14 s** |
| The film | 1920x1080, 20,492 frames, 171 MB, no quality warning |
| Memory of the studio itself | 163 MB at the start, 168 MB at the end |
| Highest load | 12.3 GB on the card, 24.1 GB of PC memory, 76 °C |
| Project as a zip, then imported as a new film | 1.0 GB, 8 s and 32 s, all 160 shots there |

There were no characters, clips or picture checks in this film. They cost extra time, see below.

Earlier tests with made-up pictures: a 250-shot film of 13 minutes was drawn as a preview in 54 s, all 18,703 frames were in place, and sound was at most 0.33 ms off. The interface stays quick with 300 shots.

## Estimate for a 10 to 15 minute episode

This is a calculation from the times above, not a test. For 13 minutes and 210 drawings:

| Step | Time |
| --- | --- |
| Research and script with the local writer | 25 min |
| Narration | 5 min |
| Drawings with character sheets, 7.5 s each | 26 min |
| Picture check, redrawing about half, second check | 55 min |
| 8 clips | 8 min |
| Music, preview, page, thumbnails, export | 6 min |
| **Computer time** | **about 2 hours** |

Without the picture check, and with a script from Claude or Codex, it is about 45 minutes. Reading the script and looking at 210 pictures yourself comes on top.

## Checks

- 304 backend tests, 7 launcher tests, 60 interface tests and 10 browser tests pass. TypeScript has no errors and the production build works.

- A real MCP client connected, listed 73 tools, and read and edited the 250-shot film. A wrong shot and an unsafe project name were refused.
- Three code reviews, of the core, the media code and the interface, found 46 defects. All were corrected.

The automatic tests replace the models with stand-ins. Evidence that the real models work comes from the films and measurements above.

## Errors met and solutions

| Problem | Solution |
| --- | --- |
| Research gave no facts for an ordinary question | It now collects useful parts of an answer, ranks them, forbids guesses, and searches with the plain title as well |
| Sound models seemed to finish in 0.01 s | Wan2GP reports audio files with other words. The wrong values were deleted and measured again. |
| The picture check approved everything | It now lists what was asked and what is drawn, then looks a second time at each complaint |
| A clip could not be made again | It starts from the drawing it was made from |
| Strong movement broke the drawing in a clip | Calmer descriptions of movement |
| Thumbnails with cut-off words or a stranger | Texts come from the narration, sheets are always passed on, and you can say what you want |
| ComfyUI could survive a crash of the studio | Windows now ends it with the studio |
| Old addresses could start a second engine beside the queue | They are switched off and answer with the right address |

## Known limits

**Not tested**

- Sound quality by ear
- A paid Higgsfield request. No credits were spent.
- Claude Code and Codex as writers inside a production, with a real account. The connection is tested with stand-ins.
- Opening `timeline.otio` in another editor, and a whole film in 4K
- An assistant outside this computer. There is no public access. The options are in [Remote use](remote.md).

**Weaknesses**

- The local writer makes factual mistakes and weak stories. Read every script before publishing.
- The picture check misses small faults, and sometimes redraws good pictures. Look at the pictures yourself.
- Faces can distort for a moment in AI clips.
- Night scenes are often too bright.
- Kokoro uses the Python environment of LocalVideoStudio. Removing that app stops narration until `VF_VOICE_PYTHON` points elsewhere.
- Muse has no direct connection. It can use the handoff file.

## Next steps

1. Install this version with `Repair_VideoForge.ps1 -Rebuild`.
2. Listen to the finished film and choose the voice for the channel.
3. Make a 3-minute film with Claude as the writer before the first full episode.
