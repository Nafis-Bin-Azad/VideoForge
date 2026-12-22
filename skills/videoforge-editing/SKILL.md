---
name: videoforge-editing
description: Make safe scoped changes to an existing VideoForge timeline and recover earlier versions.
---

# Edit an existing cut

Find the shot with `list_shots`. The job messages count shots from 1, and `offset` counts from 0. Read all settings with `inspect_scene`.

| Change | Tool |
| --- | --- |
| Project settings | `edit_project` |
| One cast member | `edit_characters` |
| Fields on one or many shots | `edit_shots` |
| Narration text | `revise_script` |
| One shot at an exact revision | `edit_timeline` |
| Swap to an existing take or sound | `replace_asset` |
| Turn a request into field changes | `suggest_edit`, then `edit_shots` |

`edit_project`, `edit_characters`, `edit_shots` and `revise_script` merge into the newest revision. The tools that take a `revision` fail if someone changed the project. Read it again and repeat only your change.

Send only the fields you mean to change. Approved shots refuse edits until the user unlocks them. `list_revisions` shows when and why each version was saved. Restore a version in the studio.

Check the shots before and after your edit, then run `run_quality_control`.
