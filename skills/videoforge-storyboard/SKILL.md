---
name: videoforge-storyboard
description: Turn a script into ordered VideoForge shots with pictures, chapters, timing and motion.
---

# Build the storyboard

`plan_visuals(project_id, revision)` fills every shot that has no prompt. Pass `shot_ids` to plan chosen shots again. It also names chapters if none exist, and sets cast, places and objects, camera, `video_prompt`, `sound_note` and important shots.

To supply your own storyboard for an empty project, use `create_storyboard`:

```json
[
  {"chapter":"The warning","line":"You could point.","prompt":"Close-up. Ori stretches one arm toward the tall grass, eyes wide.","duration":1.5},
  {"chapter":"The warning","line":"But what does your friend see?","prompt":"Wide shot. Una follows the arm and frowns at an empty hill.","duration":2.4,"clip":true}
]
```

Without `cast`, a shot gets the cast members named in its prompt. Without `duration`, the length is estimated from the line.

Later changes go through `edit_shots(project_id, {shot_id: {field: value}})`. Useful fields are `prompt`, `chapter`, `cast`, `motion`, `elements`, `transition` (`cut`, `crossfade`, `black`, `white`, `wipe`, `slide`), `pause`, `caption` and `clip`. If a new prompt shows other people, send their ids in `cast` too, because only those get their reference sheet.

Vary distance and subject between neighbours. Use transitions other than `cut` only when a chapter begins. Durations are estimates until narration is recorded. Adding, removing or reordering shots is done in the studio.
