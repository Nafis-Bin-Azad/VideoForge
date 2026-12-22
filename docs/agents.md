# Work with VideoForge from an assistant

An assistant can plan, write, draw, check and export a film through [studio_agent.py](../backend/scripts/studio_agent.py). The same tools are available as an MCP server and as a command line. Start with the [master skill](../skills/videoforge/SKILL.md) for a whole film, or a [stage skill](#skills) for one part.

## Who can do what

| Assistant | Writes scripts inside VideoForge | Controls VideoForge | How |
| --- | --- | --- | --- |
| Ollama | Yes, by default | No | Runs on this computer. Nothing is sent out. |
| Claude Code | Yes, when chosen as writer | Yes | Your own sign-in and plan limits |
| Codex | Yes, when chosen as writer | Yes | Your own sign-in and plan limits |
| Cursor | No | Yes | MCP |
| Muse, ChatGPT on the web | No | No | [File handoff](#file-handoff) |

`list_assistants` shows what is installed and prints a setup command with the paths of this computer.

When a project's `writer` is `claude` or `codex`, VideoForge starts that program without tools, in an empty temporary folder, and sends it the brief, sources and script text. Pictures, recordings and keys are not sent. If the program is not signed in or has reached its limit, the job stops with a message. VideoForge never switches writer by itself.

## Connect

Run `Start_VideoForge.bat`, then open PowerShell in the repository.

```powershell
$python = (Resolve-Path .\backend\.venv\Scripts\python.exe).Path
$agent = (Resolve-Path .\backend\scripts\studio_agent.py).Path
& $python $agent tools
& $python $agent get_system_status
```

**Claude Code**

```powershell
claude mcp add --transport stdio --scope user videoforge -- $python $agent mcp
```

**Codex**

```powershell
codex mcp add videoforge -- $python $agent mcp
```

The Codex desktop app may not put `codex` on the path. `list_assistants` then prints the command with the full path.

**Cursor and other MCP clients** use this entry in their `mcpServers` settings:

```powershell
@{ mcpServers = @{ videoforge = @{ command = $python; args = @($agent, "mcp") } } } | ConvertTo-Json -Depth 5
```

Restart the client and ask it to call `list_presets`. If Python reports that `mcp` is missing, install it with `uv pip install --python $python 'mcp>=1.16,<2'`.

The tools talk to `http://127.0.0.1:8003`. Set `VIDEOFORGE_API` to use another local port. The server accepts connections from this computer only. An online assistant sends the answers it reads from VideoForge to its provider.

## Example: a 12 minute film

Every tool takes one JSON object. The commands below use the command line. An MCP client calls the same tools with the same fields.

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
function vf($tool, $body = @{}) { $body | ConvertTo-Json -Depth 12 | & $python $agent $tool - | ConvertFrom-Json }
function wait-job($job) {
  do { Start-Sleep 20; $now = vf get_job_status @{ job_id = $job.id }; "$($now.progress)% $($now.message)" }
  while ($now.status -in 'queued','running','pausing','cancelling')
  if ($now.status -notin 'completed','review') { throw $now.message }
}
function run($tool, $more = @{}) {
  $rev = (vf get_project @{ project_id = $id }).revision
  wait-job (vf $tool (@{ project_id = $id; revision = $rev } + $more))
}
```

**1. Create the project.** The default preset is 12 minutes, 250 shots, two recurring characters. `online_research` allows search phrases made from the title to be sent to Crossref and Europe PMC.

```powershell
$film = vf create_project @{ title = "How did people communicate before words?"; online_research = $true }
$id = $film.id
```

**2. Research and write.** The script job plans about 12 chapters, writes connected narration, cuts it into exactly 250 beats, and plans each picture and move.

```powershell
run research_topic
(vf get_project @{ project_id = $id }).settings.sources
run generate_script
run verify_claims
(vf get_project @{ project_id = $id }).settings.review
```

**3. Read and correct.** Pages hold up to 50 shots.

```powershell
$page = vf list_shots @{ project_id = $id; offset = 0; limit = 50 }
$page.items | Format-Table chapter, line
vf revise_script @{ project_id = $id; lines = @{ $page.items[0].id = "Do not move. There is a lion behind your friend." } }
```

**4. Characters and voice.** Look at the sheets in the studio before going on.

```powershell
run create_character_reference
run generate_narration
```

To change one person, use `edit_characters`, then draw the sheet again:

```powershell
$ori = (vf get_project @{ project_id = $id }).settings.cast[0].id
vf edit_characters @{ project_id = $id; changes = @{ $ori = @{ look = "Two loose hairs, ochre tunic, red scarf" } } }
run create_character_reference @{ character_ids = @($ori) }
```

**5. Draw, check and repair.** A picture that fails is reported by shot number and does not stop the others.

```powershell
run batch_generate_images
run inspect_visuals
run fix_flagged
run edit_picture @{ shot_id = $page.items[4].id; instruction = "make the night sky darker" }
run batch_generate_video
```

**6. Preview and export.**

```powershell
vf run_quality_control @{ project_id = $id }
run render_preview
run export_video
```

To check a small part, run `run render_preview @{ shot_ids = @($page.items[0].id, $page.items[9].id) }`. It plays everything from the first to the last chosen shot.

The last status contains the film's local `url`. Or replace steps 2 to 6 with `run produce`. In guided mode it stops with status `review` at each checkpoint. Look at the result and run `produce` again to continue.

## Start from your own script

```powershell
$lines = vf split_script @{ text = [IO.File]::ReadAllText((Resolve-Path .\script.txt).Path) }
$film = vf create_project @{ title = "My film"; script = ($lines -join "`n") }
$id = $film.id
run plan_visuals
```

`split_script` never changes a word. `plan_visuals` adds chapters, pictures, cast and motion, and leaves the narration alone.

## File handoff

Use this for Muse, ChatGPT on the web, or a person.

1. Export: `vf export_handoff @{ project_id = $id } | ConvertTo-Json -Depth 12 | Set-Content -Encoding UTF8 handoff.json`
2. Give the file to the assistant. It contains the brief, instructions, the shape to fill in, and the current sources and script.
3. Save its answer as `result.json`. It needs only the parts that changed:

```json
{
  "sources": "Babies point before they speak. [1]\n[1] Liszkowski et al. 2004, Developmental Science",
  "evidence": [{ "title": "Twelve-month-olds point to share attention", "url": "https://..." }],
  "cast": [{ "name": "Ori", "look": "Two loose hairs, ochre tunic, red scarf" }],
  "shots": [{ "line": "Do not move.", "prompt": "Close-up. Ori freezes with one hand raised.", "chapter": "The warning" }]
}
```

4. Import:

```powershell
$result = Get-Content -Raw -Encoding UTF8 .\result.json | ConvertFrom-Json
vf import_handoff @{ project_id = $id; revision = (vf get_project @{ project_id = $id }).revision; result = $result }
```

Importing reads only those four fields. New sources are added to the existing ones. Shots with an `id` update that shot, and a changed line loses its recording. Approved shots are never changed. If the project already has shots, the answer must include the ids of the shots it changes. To add a shot, return the shot before it with its id and line, then the new one without an id. An answer inside `fill_in` or `current` is also read. Claims from another assistant are not checked, so run `verify_claims`.

## Jobs

One job runs at a time in each project.

| Status | Meaning |
| --- | --- |
| `queued`, `running` | Check again in 20 to 30 seconds. `pause_job` and `cancel_job` stop at the next safe point. |
| `review` | A guided run is waiting for approval. Start the next stage, or `produce`, to continue. |
| `paused` | Use `resume_job`. Finished pictures are kept. A paused script job starts again from the beginning. |
| `failed` | Read `message`, fix the cause, start again. |
| `completed` | Finished. The message lists shots that failed, if any. |

Job tools need the newest `revision`. `edit_project`, `edit_characters`, `edit_shots` and `revise_script` merge into the newest revision and also work during a job.

These tools cannot spend credits, approve shots, upload files, delete projects or run commands. Use the studio for those.

## Skills

Copy a folder into the skills directory of your assistant, or tell it to read the file.

| Skill | Use it for |
| --- | --- |
| [videoforge](../skills/videoforge/SKILL.md) | A whole film |
| [research](../skills/videoforge-research/SKILL.md) | Sources and claims |
| [script](../skills/videoforge-script/SKILL.md) | Narration |
| [storyboard](../skills/videoforge-storyboard/SKILL.md) | Shots, chapters and timing |
| [characters](../skills/videoforge-characters/SKILL.md) | Cast and reference sheets |
| [prompts](../skills/videoforge-prompts/SKILL.md) | Picture descriptions |
| [images](../skills/videoforge-images/SKILL.md) | Drawing and repairing pictures |
| [animation](../skills/videoforge-animation/SKILL.md) | Camera moves and coded scenes |
| [video](../skills/videoforge-video/SKILL.md) | Generated clips |
| [audio](../skills/videoforge-audio/SKILL.md) | Narration, music and effects |
| [editing](../skills/videoforge-editing/SKILL.md) | Safe changes to a cut |
| [quality](../skills/videoforge-quality/SKILL.md) | Review |
| [production](../skills/videoforge-production/SKILL.md) | Preview and export |

## Test

`& $python -m pytest -q backend/tests/test_studio_agent.py backend/tests/test_studio_script.py` checks the tools, MCP connection, writers and handoff without a model, network or graphics card.
