---
name: videoforge-characters
description: Choose, invent or copy recurring people, places and objects and make the reference pictures that keep them consistent.
---

# Keep people, places and objects consistent

A film starts with no baked-in mascots. Use `cast_plan` `invent` to propose a story cast, `none` for crowds and places, or `manual` for your own people. Copy saved cards with `list_characters` and `add_from_library`.

Every drawing that includes a character starts from the character's `sheet`.

1. Read the cast with `get_project`. Describe each person with `look`, `hair`, `face`, `clothing`, `body` and `palette`. Short and concrete works best. One signature colour helps.
2. Change people with `edit_characters`. To add or remove people, send the whole `cast` list with `edit_project`.
3. Run `create_character_reference` for missing sheets. Pass `character_ids` to redraw some. A new description needs a new sheet.
4. **Look at the sheets before the batch.** A wrong sheet repeats its mistake in every picture.
5. Optional: `create_views` draws front, side, three-quarter and three expressions from the sheet. The studio then uses the side view for walking shots and a face for close-ups.

Places, props, maps and objects that appear more than once are `elements` of the film, with `kind`, `name` and `look`. The script step proposes some. Run `create_elements` to draw their reference pictures.

A shot uses a character when its `cast` lists the id, and a place or object when `elements` does. `generate_script` and `plan_visuals` set both from the names in the prompt. After editing a prompt by hand, update them too. A shot holds up to four people and four elements. Crowds are many figures, not two named mascots.

`rig` is `scout` or `friend` only for the two coded figures. Leave it empty for invented characters.

Save a reusable card with `save_character`. `kind` can also be `place`, `prop`, `map` or `object`. A film works with a copy, so later changes do not reach the library. `get_bible` returns the character and style bible as readable text.
