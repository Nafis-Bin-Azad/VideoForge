---
name: videoforge-research
description: Build a traceable source register for a VideoForge explainer, online or from supplied notes.
---

# Build the source register

Everything factual in the film must come from the `sources` text. The writer refuses to start without it and drops numbers it cannot find there.

- **Online:** set `online_research` to true with `edit_project`, then call `research_topic(project_id, revision)`. The local model turns the title into five search phrases. These and the title go to Crossref and Europe PMC. Films about history or business also search OpenAlex. Wikipedia is only used after the owner has set a contact address. Instructions count as part of the topic only when they are six words or fewer. Notes, script and pictures are never sent.
- **Supplied:** call `import_research` with the complete register. It replaces the old text, so include earlier entries.

The result also has a `dossier` in `get_project`: a summary, story `angles` and `claims` marked `supported`, `doubtful` or `unchecked`. Let the user choose an `angle` before the script is written. To set it, read the dossier, change `angle`, and send the whole `dossier` with `edit_project`.

`research_topic` appends. Existing notes stay, new citations continue the numbering, and papers already listed are skipped. Run it again after changing the title to a narrower question.

Write one claim per line with a citation number, then the numbered sources. Keep names, dates and numbers exact. Mark disputed findings as disputed. A 13-minute film needs roughly 30 to 40 distinct facts. With fewer, the script leans on everyday observations and gets thinner. One request holds about 22,000 characters of sources with Ollama and 80,000 with every other writer. Shorten a longer register, or the end of it is not read.

The results are abstracts, not full papers. Read the important ones yourself and report claims that still need a human check.
