---
name: videoforge-production
description: Run a VideoForge film through preview and final export and verify the delivered files.
---

# Finish the film

Before the preview, every shot needs narration and a picture. Check with `run_quality_control`.

1. `render_preview` makes a small film. Wait for the job, open its `url`, and watch it to the end. Pass `shot_ids` to render only the part from the first to the last of them.
2. Fix what you found. Only changed shots are rendered again.
3. Make the page text and thumbnails now, so the export includes them. See the publish skill.
4. Get approval, then call `export_video`. Resolution comes from the project's `height` (1080, 1440 or 2160), captions from `captions` (`off`, `line`, `words`).
5. Open the finished film. Check duration, sound, chapter changes, opening and ending.

`produce` does all of this. In guided mode it stops at each checkpoint with status `review`. Look at the result, get approval, and call `produce` again. After an approved preview it goes on to the export. If something changed, it renders a new preview first. In manual mode it refuses, so call single stages.

If a job ends with `Finished with gaps`, the message names the failed shots, and there may be no film. Check that `result` is not empty. Repair the shots and run the stage again. If a call times out, check `list_jobs` before starting anything else.

The export folder is `C:\AI\VideoForgeStudio\outputs\<project id>\<result>`. It holds the film, subtitles, separate sound tracks, `publish.txt`, `timeline.otio` and the project.

Hand over the project id, revision, film link, sources and open issues. Uploading to YouTube is a separate decision for the user.
