---
name: videoforge-prompts
description: Write and refine VideoForge picture prompts and single picture edits.
---

# Write picture prompts

A prompt describes one drawing: camera distance, who, action, object and place, in 15 to 35 words. Style and character looks are added automatically, so leave them out.

> Wide shot from a low angle. Ori throws a small stone at Una's back while two yellow eyes glow in the tall grass behind them.

- Use cast names exactly and describe everyone else in a few words.
- Give each face an emotion and each body an action.
- Turn abstract ideas into events. "Trust" becomes one person holding the rope while another climbs down.
- Never ask for words, signs, labels or numbers in the picture. Use captions, or a stage prop, for text.
- Do not repeat the staging of the shots next to it.

`edit_shots` saves prompts and does not redraw. Use `regenerate_shots` for a new picture. Use `edit_picture` to change one thing, such as "make the scarf red", and keep the rest.
