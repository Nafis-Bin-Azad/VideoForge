---
name: videoforge-characters
description: Choose, invent or copy recurring characters and pin the sheets that keep them consistent.
---

# Keep characters consistent

A film starts with no baked-in mascots. Use `cast_plan` `invent` to propose a story cast, `none` for crowds and places, or copy people with the library.

A cast member has a `name`, a `look` and a `sheet`. Every drawing that includes the character is generated from the sheet.

1. List saved people with `list_characters`. Save a reusable card with `save_character`.
2. Read the film cast with `get_project`. To change a person, use `edit_characters`. To add or remove people, send the whole `cast` list with `edit_project`.
3. Run `create_character_reference(project_id, revision)` for missing sheets. Pass `character_ids` to redraw a sheet.
4. Look at the sheets before the batch. A wrong sheet repeats its mistake in every picture.

A shot uses a character when its `cast` lists the character's id. `generate_script` and `plan_visuals` set this from the names in the prompt. After editing a prompt by hand, update `cast` too. A shot holds up to four people. Crowds are many stick figures, not two named mascots.

`rig` is `scout` or `friend` only for those two coded figures. Leave it empty for invented characters so each one gets a unique sheet.
