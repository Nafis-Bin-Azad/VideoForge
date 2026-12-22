# Local API

The studio page, the command line and the agent tools all use this API. It answers only on this computer and has no login.

| | |
| --- | --- |
| Address | `http://127.0.0.1:8003/api/studio` |
| Full description of every field | `http://127.0.0.1:8003/openapi.json` |
| Is it running? | `GET http://127.0.0.1:8003/api/health` |

Bodies and answers are JSON. Unknown fields are refused in most bodies, so a typing mistake is reported and not ignored. Ids are 32 characters, `0-9` and `a-f`. An `asset` is an id with a file ending, such as `….png`.

The other addresses under `/api`, such as `/api/projects` and `/api/pipeline`, belong to the first VideoForge. Do not use them for films. Those that would start an engine outside the queue answer 410.

## First example

PowerShell:

```powershell
$api = "http://127.0.0.1:8003/api/studio"
$body = @{ items = @(@{ prompt = "A fox under a street lamp, ink cartoon"; aspect = "16:9"; seed = 7 }) } | ConvertTo-Json -Depth 6
$job = Invoke-RestMethod "$api/generate/pictures" -Method Post -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes($body))
while ($job.status -in "queued", "running", "pausing", "cancelling") {
  Start-Sleep 5
  $job = Invoke-RestMethod "$api/jobs/$($job.id)"
  "$($job.progress)%  $($job.message)"
}
$job.assets | ForEach-Object { Invoke-WebRequest "http://127.0.0.1:8003$($_.url)" -OutFile $_.key }
```

curl. In Windows PowerShell write `curl.exe`, and keep the body in a file:

```powershell
'{"items":[{"prompt":"A fox under a street lamp, ink cartoon","seed":7}]}' | Set-Content -Encoding ascii body.json
curl.exe -s -X POST http://127.0.0.1:8003/api/studio/generate/pictures -H "Content-Type: application/json" -d "@body.json"
curl.exe -s http://127.0.0.1:8003/api/studio/jobs/JOB_ID
```

## Errors

| Status | Meaning | What to do |
| --- | --- | --- |
| 403 | The request did not come from this computer | See [Remote use](remote.md) |
| 404 | Unknown film, shot, model, job or file | Check the id |
| 409 | Not possible right now. `detail` says why in plain words. | Read it. Typical: old revision, approved shot, film already has a job, licence not accepted, too little disk space. |
| 413 | The upload is too large | Use a smaller file |
| 422 | A field is missing, unknown or out of range. `detail` is a list with `loc` and `msg`. | Fix the body |
| 503 | An engine or Ollama does not answer or is not installed | Check `GET /status` and `GET /catalog` |
| 500 | A fault in the studio | See `backend\data\logs\video_forge.log` |

Except for 500, repeating the same request will not help until the cause has changed.

## Films and revisions

A film is one document called `cut`. Each save makes a new revision.

- `POST /projects/{pid}/edits` merges only the fields you send into the newest version. **Prefer this.** It is safe while a job runs.
- `PUT /projects/{pid}?revision=N` replaces the whole film and answers 409 if someone saved in between.
- A shot with `approved: true` cannot be changed. Send `approved: false` by itself first.
- A changed `line` loses its recording.

```powershell
$edit = @{ shots = @{ $shotId = @{ prompt = "Wide shot. Ori waves from the hill." } } } | ConvertTo-Json -Depth 6
Invoke-RestMethod "$api/projects/$filmId/edits" -Method Post -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes($edit))
```

| Route | What it does |
| --- | --- |
| `GET /projects` | List of films |
| `POST /projects` | New film. Send a cut with at least `title`. Start from the `cut` of a preset. |
| `GET /projects/{pid}` | The film. `?revision=N` gives an earlier version. |
| `PUT /projects/{pid}?revision=N` | Replace the whole film |
| `POST /projects/{pid}/edits` | `{cut, shots, people}`: change single fields |
| `GET /projects/{pid}/revisions` | Saved versions |
| `GET /projects/{pid}/qc` | Missing media, cut-off narration, held frames, repeated pictures |
| `POST /projects/{pid}/suggest` | `{shot_id, revision, instruction}`: proposes field changes for one shot. Saves nothing. |
| `GET /projects/{pid}/bible` | Character and style bible |
| `GET /presets` | Film formats |
| `POST /split` | `{text}`: divides prose into narrated beats without changing a word |
| `POST /import` | New film from a project zip or JSON, sent as form field `file` |
| `GET /legacy`, `POST /legacy?id=…` | VideoForge2 archive: list, and make a working copy |

## Jobs

Everything slow is a job in one queue. One job works at a time on the whole computer. A film can have one unfinished job, apart from paused ones and ones waiting for review.

```powershell
$film = Invoke-RestMethod "$api/projects/$filmId"
$body = @{ action = "images"; targets = @(); revision = $film.revision } | ConvertTo-Json
$job = Invoke-RestMethod "$api/projects/$filmId/jobs" -Method Post -ContentType "application/json" -Body $body
```

The body has `action`, and optionally `targets` (ids), `target` (one id), `instruction` and `revision`. An old `revision` is refused. Leave it out to use the newest film.

| Action | Targets | What it does |
| --- | --- | --- |
| `research` | none | Sources, claims and story angles. Needs `online_research`. |
| `script` | none | Script with pictures and motion, for a film without shots |
| `verify` | none | Compares the script with its sources |
| `plan` | shots | Picture descriptions, cast, camera and sound notes |
| `cast` | characters | Character sheets |
| `views` | characters | Front, side, three-quarter and three expressions from the sheet |
| `elements` | places, props, maps, objects | Reference pictures |
| `narrate` | shots | Narration |
| `images` | shots | Pictures |
| `edit` | one shot | Changes the picture. Needs `instruction`. |
| `vision` | shots | Checks pictures and saves `concerns` |
| `fix` | shots | Redraws pictures with concerns, at most twice |
| `upscale` | shots | Enlarges and sharpens. Adds no new detail. |
| `video` | shots | Clips |
| `sounds` | shots | Built-in effects |
| `music` | none | Background music. `instruction` is the mood. |
| `preview` | shots | Small film, from the first to the last target |
| `export` | none | Final film and package |
| `publish` | none | Titles, description and tags |
| `thumbnails` | none | Three thumbnails, 1280 x 720 |
| `produce` | none | All missing steps in order. After a `Review preview` stop, start `export` instead. |

Without targets a job does what is missing. With targets it makes those again.

| Route | What it does |
| --- | --- |
| `POST /projects/{pid}/jobs` | Start an action |
| `GET /projects/{pid}/jobs` | Last 50 jobs of a film |
| `GET /jobs?status=&limit=` | Jobs of all films. `status` is `active` or a list with commas. |
| `GET /jobs/{job}` | One job |
| `POST /jobs/{job}/pause`, `/resume`, `/cancel`, `/retry` | Control it. `retry` makes a new job for the unfinished part. |

Useful fields of a job: `status`, `progress` (0 to 100), `message`, `result` (id of a finished preview or export) and `assets` (files of a job without a film). The [statuses](agents.md#jobs) are explained with the agent tools. `completed` can still mean gaps. Check `message`, and check `result` when you expect a film.

## Pictures and clips without a film

| Route | Body |
| --- | --- |
| `POST /generate/pictures` | `{items: [1 to 200 pictures]}` |
| `POST /generate/clips` | `{items: [1 to 20 clips]}` |
| `POST /tools/upload` | Form field `file`. Returns `project`, `key` and `url`. Use `{project, asset: key}` as a reference. |
| `POST /tools/image` | `{prompt, style, character_ids}`: one picture. An empty style means the house style. |
| `POST /tools/animate` | `{project, image, prompt, duration}`: one clip from a picture |

A picture has `prompt`, and optionally `model`, `negative`, `style`, `aspect` (`16:9`, `9:16`, `1:1`, `4:3`), `size` (`draft`, `standard`, `large`), `seed`, `steps`, `references` (up to 10 `{project, asset}`), `character_ids`, `edit` (change the first reference) and `name`.

A clip has `prompt`, and optionally `model`, `start` and `end` (`{project, asset}`), `seconds` (2 to 10), `seed` and `aspect`. A clip needs a prompt or a start picture.

## Media and library

| Route | What it does |
| --- | --- |
| `GET /projects/{pid}/media/{asset}` | The file |
| `GET /projects/{pid}/receipts/{asset}` | How it was made: model, settings, time |
| `POST /projects/{pid}/assets?kind=visual` | Upload into a film, form field `file`. `kind` is `visual` or `audio`. |
| `GET /generations` | Everything made or imported. Filters: `kind`, `model`, `project`, `search`, `favorite`, `offset`, `limit`. |
| `PATCH /generations/{id}` | `{favorite: true}` |
| `DELETE /generations/{id}` | Hides it from the lists. The file stays. |
| `POST /projects/{pid}/attach` | `{project, asset, shot}`: copies an asset into a film, with `shot` onto that shot |
| `GET /sounds` | Built-in effects |
| `POST /projects/{pid}/sounds` | `{name, shot, at, gain}`: puts an effect on a shot |

## Characters, places and objects

| Route | What it does |
| --- | --- |
| `GET /characters` | Library cards. `?kind=` is `character`, `place`, `prop`, `map` or `object`. `?deleted=true` shows removed ones. |
| `POST /characters`, `PUT /characters/{cid}` | Add or change a card |
| `DELETE /characters/{cid}`, `POST /characters/{cid}/restore` | Remove it, bring it back |
| `POST /characters/sheet` | Upload a picture, form field `file`. Use the returned `key` as `sheet`. |
| `GET /library/media/{key}` | A library picture |
| `POST /projects/{pid}/library` | `{ids}`: copy cards into a film |
| `POST /projects/{pid}/characters/{cid}/library` | Save a film's character to the library |
| `POST /projects/{pid}/elements/{cid}/library` | Save a film's place or object to the library |

## Finished films and publishing

| Route | What it does |
| --- | --- |
| `GET /projects/{pid}/exports/{key}/film.mp4` | The film. `key` is the `result` of the job. Other files of the export have the same address with their own name. |
| `GET /projects/{pid}/exports/{key}/files/{name}` | Text files as a download, for example `captions.srt` or `timeline.otio` |
| `GET /projects/{pid}/exports/{key}/package` | The whole project as a zip. Not for previews. |
| `GET /projects/{pid}/publish.txt` | Page text, ready to paste |
| `POST /projects/{pid}/thumbnails/{index}` | `{text}`: new words on a thumbnail, counted from 0. Empty text removes them. |

## Models and computer

| Route | What it does |
| --- | --- |
| `GET /catalog` | Models with state, licence and times measured here. Also presets, card and disk. |
| `POST /catalog/{model}/license` | `{accept: true}`. **Only on the owner's own decision.** |
| `POST /catalog/{model}/install` | Downloads missing files as a job |
| `POST /benchmark` | `{models, repeats}`, 1 to 3 repeats |
| `GET /hardware` | Graphics card, memory, disk and the running job |
| `GET /status` | Engines, Ollama models, voice, Higgsfield program |
| `GET /models` | Older file inventory. Use `/catalog` to choose a model. |

## Assistants and settings

| Route | What it does |
| --- | --- |
| `GET /assistants` | Installed writers and assistants with setup commands |
| `GET /projects/{pid}/handoff` | File for an assistant without access to this computer |
| `POST /projects/{pid}/handoff?revision=N` | Merge its answer |
| `GET /settings`, `PUT /settings` | Studio settings. Saved keys are never sent back. You only see that one exists, such as `has_gemini`. |

## Paid cloud requests

`POST /projects/{pid}/higgsfield` can spend money. It needs the exact prompt, a model, a credit limit and `approved: true` for one shot. An agent must not send it. See [Higgsfield](higgsfield.md).
