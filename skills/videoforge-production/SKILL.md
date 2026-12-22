---
name: videoforge-production
description: Run a VideoForge project through preview and final export and verify the delivered files.
---

# Finish the film

Before the preview, every shot needs narration and a picture. Check with `run_quality_control`.

1. `render_preview` makes a small film. Wait for the job, open its `url`, and watch it to the end. Pass `shot_ids` to render only the part from the first to the last of them.
2. Fix what you found. Only changed shots are rendered again.
3. Get approval, then call `export_video`. Resolution comes from the project's `height`, captions from `captions`.
4. Open the finished film. Check duration, sound, chapter changes, opening and ending.

`produce` does all of this. In guided mode it stops at each checkpoint with status `review`. Look at the result, get approval, and call `produce` again to continue. In automatic mode it runs to the export. In manual mode it refuses, so call single stages.

If a job ends with `Finished with gaps`, the message names the failed shots. Repair them and run the stage again. If a call times out, check `get_job_status` before starting anything else.

Hand over the project ID, revision, film link, sources and open issues. Uploading to YouTube is a separate decision for the user.
