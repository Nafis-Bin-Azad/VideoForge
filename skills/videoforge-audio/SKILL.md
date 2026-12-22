---
name: videoforge-audio
description: Record narration and add pauses, background music and sound effects in VideoForge.
---

# Record the narration

`generate_narration(project_id, revision)` records every missing line. Add `shot_id` for one shot. Recording sets the real length of each shot, so do it before judging pace or making clips.

- `voice_engine` is `kokoro` (fast) or `qwen3` (follows a mood). Only `qwen3` uses `delivery`, for example "quiet and amazed". Set `delivery` for the film with `edit_project`, or for one line with `edit_shots`.
- `voice` and `voice_speed` are project settings.
- `pronunciations` maps a written word to a spoken spelling, for example `{"Homo":"Hoh-moh"}`. Captions keep the written form.
- After changing any of these, record again. `generate_narration` without a shot only fills gaps, so pass each `shot_id` that has to change.
- `pause` on a shot adds silence after the line. Use 0.3 to 0.8 seconds after a reveal or at the end of a chapter.
- `gain` sets narration volume. `clean_audio` lowers noise in an imported recording.

Listen to names, dates and joins. A changed line loses its recording.

# Effects and music

`place_sounds` puts a few built-in effects on shots that have none. A short `sound_note` on a shot, such as "door creaks" or "campfire", guides it. Few effects work better than many.

`make_music` composes one quiet instrumental piece as long as the film. Run it after the narration, because the length has to be known. `music_gain` sets the volume, and `duck` lowers it while someone speaks.

For your own sound or music, the user imports it in the studio. `search_assets` finds it, and `attach_asset` puts it on a shot. For music, attach it without a shot, then set the returned `asset` as `music` with `edit_project`. Keep its licence.
