---
name: videoforge-audio
description: Record and adjust local Kokoro narration, pauses, music and effects in VideoForge.
---

# Record the narration

`generate_narration(project_id, revision)` records every missing line. Add `shot_id` for one shot. Recording sets the real length of each shot, so do it before judging pace or making clips.

- `voice` and `voice_speed` are project settings. Change them with `edit_project`, then record again.
- `pronunciations` maps a written word to a spoken spelling, for example `{"Homo":"Hoh-moh"}`. Captions keep the written form.
- `pause` on a shot adds silence after the line. Use 0.3 to 0.8 seconds after a reveal or at the end of a chapter.
- `gain` sets narration volume. `effect` and `effect_gain` add a sound that is already in the project. Attach it with `replace_asset`.
- `music`, `music_gain` and `duck` are project settings. Import music in the studio and keep its license.

Listen to names, dates and joins. A changed line loses its recording and must be recorded again.
