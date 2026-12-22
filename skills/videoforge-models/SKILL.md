---
name: videoforge-models
description: Choose, install and measure the local picture, clip, voice and music models of VideoForge, and respect their licences.
---

# Choose a model

Leave `image_model` and `video_model` on `auto` unless there is a reason. Call `list_models` to see `ready`, `reason`, `license`, `max_refs`, `best_for` and `measured`. An id that is not in that list does not exist here.

| Need | Id |
| --- | --- |
| Most illustrations, a character from its sheet | `flux2_klein_4b` |
| Several people, crowds, thumbnails, more than 4 references | `flux3_klein` |
| Scenes without recurring characters | `z_image` |
| Leave something out with a negative prompt | `z_image_base` |
| Follow a sketch | `z_image_control2_1` |
| Picture to clip, or a clip that ends on a given picture | `ltx25` |
| Clips without LTX 2.5 | `ltx2_22B_distilled_gguf_q4_k_m` |
| Narration | `voice_engine`: `kokoro`, or `qwen3` to follow a `delivery` |
| Music | `make_music` uses `ace_step_v1_5` |

Set a model for a film with `edit_project`, for one shot with `edit_shots`. `performance` sets the general balance: `draft`, `fast`, `balanced`, `high`, `low_vram`, `cloud_hybrid`.

**Install:** `install_model` downloads several GB as a job. Tell the user the size (`missing_bytes`) and get a yes first. If `reason` says that VideoForge cannot download a model, point the user to the setup guide, `docs/models.md`.

**Measure:** `benchmark_models` makes real timed runs. Give only numbers from `measured`, never estimates as if they were measured. `null` means not measured.

**Licences:** a model with `gate: true` and `accepted: false` needs the owner's own decision in **Models**. Never accept it for them, also not through the command line or the API. MiniMax H3 is not licensed in the EU, the UK, the USA or South Korea, and films made with it may not be shown there. Do not suggest it for a public worldwide channel unless the owner has a separate licence.

One model works at a time. Wan2GP and ComfyUI never run together, and VideoForge starts and stops both. Do not start them yourself.
