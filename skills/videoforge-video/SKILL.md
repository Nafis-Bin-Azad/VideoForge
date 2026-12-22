---
name: videoforge-video
description: Create short local video clips from VideoForge pictures or a standalone still.
---

# Make video clips

Without a film: `generate_clips` makes 1 to 20 clips from text, a `start` picture, or a `start` and an `end` picture. `animate_still` makes one clip from a still. Play the result in the studio.

For a film, flag shots with `clip: true` through `edit_shots`, or keep the choice made by `generate_script`. Most explainer shots should use camera motion or coded stick-figure animation. Use a clip only when the shot really needs generated motion. Run `batch_generate_video` after the user has seen the pictures. Shots that are locked with **Approve** are skipped. `generate_video` makes one clip.

The current picture becomes the first frame. Write into `video_prompt` only what moves. Leave the camera still unless the shot needs it. Pick shots with one clear movement: running, falling, fire, water, a head turning. Clips last at most about 10 seconds. The studio does not use sound from a clip.

`video_model` can stay `auto`. It takes LTX 2.5 if it is ready, otherwise LTX-2.3. See the models skill before choosing MiniMax H3, because its licence excludes many countries.

A clip replaces the picture and keeps it as a take. Watch the start, middle and end for drifting faces and extra limbs. If it fails, restore the picture with `replace_asset` and use camera motion or a coded stage scene.
