---
name: videoforge-images
description: Draw, redraw, correct and check VideoForge illustrations, including standalone stills.
---

# Draw the pictures

| Need | Tool |
| --- | --- |
| One still from a prompt | `generate_still` |
| Every missing picture | `batch_generate_images` |
| One shot | `generate_image` |
| Several shots again | `regenerate_shots` with `shot_ids` |
| Change one detail | `edit_picture` with an instruction |
| Check new pictures | `inspect_visuals` |
| Redraw what was flagged | `fix_flagged` |

`generate_still` does not need a film. Pass library `character_ids` when the same person must stay on model. Film shots still use `generate_image` or `batch_generate_images`.

The previous picture stays in the shot's `takes`. Put it back with `replace_asset`. Each flagged shot is redrawn at most twice. After that, rewrite its prompt.

Only the local vision model sees pictures. It checks for a wrong scene, a character off model, broken drawing and stray writing. It misses things, so look at the pictures yourself.
