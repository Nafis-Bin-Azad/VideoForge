---
name: videoforge-video
description: Create short local video clips from VideoForge pictures or a standalone still.
---

# Make video clips

For a standalone still, call `animate_still` with the still's project and image key. Play the result in the studio.

For a film, flag shots with `clip: true` through `edit_shots`, or keep the choice made by `generate_script`. Most explainer shots should use camera motion or coded stick-figure animation. Use LTX only when the shot really needs generated motion. Run `batch_generate_video` after the pictures are approved. `generate_video` makes one clip.

The current picture becomes the first frame. The motion prompt keeps the same character names and looks. Pick shots with one clear movement: running, falling, fire, water, a head turning. Clips last at most about 10 seconds.

A clip replaces the picture and keeps it as a take. Watch the start, middle and end for drifting faces and extra limbs. If it fails, restore the picture and use camera motion or a coded stage scene.
