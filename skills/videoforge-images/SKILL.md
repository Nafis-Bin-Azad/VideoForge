---
name: videoforge-images
description: Draw, redraw, correct and check VideoForge illustrations, in a film or on their own.
---

# Draw the pictures

| Need | Tool |
| --- | --- |
| Every missing picture of a film | `batch_generate_images` |
| One shot | `generate_image` |
| Several shots again | `regenerate_shots` with `shot_ids` |
| Change one detail | `edit_picture` with an instruction |
| Check new pictures | `inspect_visuals` |
| Redraw what was flagged | `fix_flagged` |
| A larger, sharper copy | `upscale_pictures`. It adds no new detail. |
| 1 to 200 pictures without a film | `generate_pictures` |
| One quick picture in the house style | `generate_still` |

An item of `generate_pictures` needs a `prompt`. Useful extras: `style`, `aspect`, `size`, `seed`, `references`, `character_ids` for people from the library, and `edit: true` to change the first reference. Without `style` there is no fixed drawing style, so give all pictures of a set the same one. Finished files are in `assets` of `get_job_status`. `attach_asset` copies one into a film.

For one demanding shot set `important: true` or an `image_model` with `edit_shots`. `lock_seed: true` repeats the same variation when you draw again.

The previous picture stays in the shot's `takes`. Put it back with `replace_asset`. Each flagged shot is redrawn at most twice. After that, rewrite its prompt.

A local vision model checks for a wrong scene, a character or object off model, broken drawing, extra people and stray writing. It misses things, so look at the pictures yourself.
