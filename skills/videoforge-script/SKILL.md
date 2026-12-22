---
name: videoforge-script
description: Draft, import or revise evidence-based narration for a VideoForge explainer.
---

# Write the narration

**From sources:** `generate_script(project_id, revision)` needs an empty project with sources. It plans chapters, writes connected prose, cuts it into exactly `target_shots` beats and plans every picture. The project's `writer` decides who writes: `ollama` runs locally, `claude`, `codex`, `openrouter`, `gemini` and `groq` send the brief, sources and script text to that service under the user's own account. Change it only when the user asks.

**From an existing script:** `split_script(text)` returns beats of 8 to 22 words without changing a word. Pass them as `script` to `create_project`, or to `import_script` for an empty project, one per line, then run `plan_visuals`. It writes pictures, cast and motion and leaves the narration alone.

**Revising:** `revise_script(project_id, {shot_id: text})` changes many lines at once and clears their old recordings. `suggest_edit` returns a proposal for one shot without saving it.

Check the result by reading it aloud. The first three lines must put the viewer inside a problem. Each chapter must follow from the last one. Look for repeated examples, stock phrases, and claims the sources do not support. The ending must answer the opening and finish with one short invitation. Then run `verify_claims`.

Length: count on 2.4 words a second. 13 minutes is about 1,870 words, or 9 words for each of 210 shots.
