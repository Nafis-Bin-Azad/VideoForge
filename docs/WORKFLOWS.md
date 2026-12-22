# Workflows

Recipes to copy into PowerShell. Run them in the VideoForge folder with the studio running:

```powershell
[Console]::OutputEncoding = [Text.UTF8Encoding]::new()
.\videoforge.cmd start
.\videoforge.cmd doctor
```

If `doctor` shows `FAIL`, fix that first. All commands are explained in [Command line](CLI.md). An assistant with [MCP tools](agents.md) can follow the same steps.

## One instruction to a finished 13-minute film

The result: 210 pictures, narration, sound, music, a 1080p film, page text and three thumbnails.

```powershell
$job = .\videoforge.cmd --json project create --title "Who taught the first humans to talk?" --preset drawn-origins --minutes 13 --shots 210 --online-research --mode automatic --run | ConvertFrom-Json
$job.message
$film = $job.project
```

The `drawn-origins` format has the channel's look and two recurring characters. Without `--preset` you get the plain ink format.

**Read the script before you publish.** The local writer makes a usable draft, not a good episode. For a better story, ask Claude or Codex to write it, [as described for assistants](agents.md).

This takes about 2 hours on this PC, by [estimate](engineering-report.md#estimate-for-a-10-to-15-minute-episode). You can close the window. The job goes on in the studio, where **Queue** shows it.

The studio researches the topic, writes the script, draws the characters, records the voice, draws and checks the pictures, makes the marked clips, adds sound and music, renders a preview and the film, then writes the page text and draws thumbnails.

The export folder also holds the page text and the thumbnails.

```powershell
if ($job.status -ne "completed" -or -not $job.result) { throw $job.message }
$final = .\videoforge.cmd --json project render $film | ConvertFrom-Json
Invoke-Item "C:\AI\VideoForgeStudio\outputs\$film\$($final.result)"
```

| File | Use |
| --- | --- |
| `film.mp4` | Upload this |
| `publish.txt` | Titles, description with chapters and sources, tags |
| `thumbnails\` | `thumbnail-1`, `thumbnail-2`, `thumbnail-3` |
| `captions.srt` | Subtitles |

**Before you upload:** watch the whole film and read the claims marked doubtful under **Research**. Automatic checks miss errors.

Good to know:

- 150 to 250 pictures suit 13 minutes. That is one picture every 3 to 5 seconds.
- `--sources notes.txt` uses your own notes. You can use it instead of `--online-research` or with it. If the film already has notes, `produce` does not search by itself. Run `project research` first, then `project produce`.
- `--performance draft` is good for a first test. It skips picture checks, sounds and music.
- `--preset drawn-origins` brings the characters Ori and Una.
- If the message starts with `Finished with gaps`, it names the shots that failed. Run `.\videoforge.cmd project resume $film`.

## Your own script

Your words are never changed. The studio needs one line for each picture. If your text is ordinary prose, let the studio divide it:

```powershell
$api = "http://127.0.0.1:8003/api/studio"
$body = @{ text = [IO.File]::ReadAllText("$PWD\script.txt") } | ConvertTo-Json
$lines = (Invoke-RestMethod "$api/split" -Method Post -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes($body))).lines
[IO.File]::WriteAllLines("$PWD\shots.txt", $lines)
$lines.Count
```

Look at `shots.txt`. Join or split lines if you like. Then make the film:

```powershell
.\videoforge.cmd project create --title "My film" --script shots.txt --minutes 13 --mode automatic --run
```

Set `--minutes` to about the real length. 145 spoken words are about one minute. Leave out `--run` if you want to look first.

To plan the pictures yourself as well, use a JSON file with `shots`. [examples/who-taught-us-to-talk.json](../examples/who-taught-us-to-talk.json) is a complete short film with lines, pictures, characters and clips:

```powershell
.\videoforge.cmd project create --spec examples\who-taught-us-to-talk.json --run
```

## Many pictures from a JSON file

```json
{
  "style": "Hand-drawn ink cartoon, thick black outlines, flat muted colours on warm paper.",
  "aspect": "16:9",
  "model": "auto",
  "shots": [
    {"name": "fire", "prompt": "Two early humans stare at each other over a small campfire.", "seed": 11},
    {"name": "red scarf", "prompt": "Make the scarf red.", "references": ["C:/Temp/scarf.png"], "edit": true},
    "A lion hides in tall yellow grass."
  ]
}
```

```powershell
.\videoforge.cmd image batch --input pictures.json --out C:\Temp\pictures
```

- `style`, `aspect`, `model`, `size` and `negative` at the top apply to every picture. An entry can override them.
- An entry is a text, or an object with `prompt` and optionally `name`, `seed`, `steps`, `references`, `character_ids`, `edit` and the shared fields. A simple list of entries also works.
- One file can hold 200 pictures. Split longer lists.
- A bad picture does not stop the others. `.\videoforge.cmd jobs retry JOB_ID` makes only the missing ones. Save those to a different folder, because their numbers start at 001 again.

Pictures made this way are in the **Asset library**. **Add to a film** copies one into a film.

## Change one scene

```powershell
$film = "My film"
.\videoforge.cmd scene show $film 12
.\videoforge.cmd scene regenerate $film 12 --change "make the night sky darker"
.\videoforge.cmd project preview $film --shots 11,13
.\videoforge.cmd project render $film
```

Only changed shots are rendered again.

- **New picture:** `--prompt "…"` in place of `--change`.
- **New words:** put them in a file, then record the shot.

```powershell
$shot = (.\videoforge.cmd --json scene show $film 12 | ConvertFrom-Json).id
@{ shots = @{ $shot = @{ line = "Nobody knows who spoke first." } } } | ConvertTo-Json -Depth 5 | Set-Content -Encoding utf8 change.json
.\videoforge.cmd project edit $film --input change.json
.\videoforge.cmd project narrate $film --shots 12
```

- **AI clip:** `scene regenerate $film 12 --what clip`. The picture becomes the first frame. If the shot already shows a clip, bring back its picture first.
- **Go back:** open the shot and choose one under **Earlier versions**.
- **The shot is approved:** unlock it in the studio first.

## Continue after a crash or a restart

Finished pictures, recordings and clips are already saved.

```powershell
.\videoforge.cmd start
.\videoforge.cmd jobs list --status active
.\videoforge.cmd jobs resume JOB_ID
.\videoforge.cmd jobs show JOB_ID --wait
```

After a restart, an interrupted job is `paused`. `jobs resume` continues it. A paused script job begins the script again.

If the job is `failed`, read its message and fix the cause. Then use `jobs retry JOB_ID`, or `project resume FILM` for a whole film.

To continue without pressing anything, switch on **Settings > Continue interrupted jobs after a restart**. A job that breaks down three times is then left alone. Paid cloud requests are never repeated.

## Approve step by step

Guided mode stops after the steps you choose.

```powershell
$film = (.\videoforge.cmd --json project create --title "Why do we dream?" --minutes 13 --shots 200 --online-research --mode guided | ConvertFrom-Json).id
'{"cut":{"checkpoints":["script","cast","images","preview"]}}' | Set-Content -Encoding ascii stops.json
.\videoforge.cmd project edit $film --input stops.json
.\videoforge.cmd project produce $film
```

Possible stops: `research`, `script`, `cast`, `narrate`, `images`, `video`, `preview`.

At each stop the command ends with exit code 5 and the message says what to review. Look at it in the studio and correct what you want. **Approve and continue** in the studio, or this command, goes on:

```powershell
.\videoforge.cmd project resume $film
```

After the `preview` stop, `resume` goes on to the finished film. If you changed something, it shows a new preview first.

An assistant should wait for the owner's yes at each stop.

Guided mode does not add sounds, music, page text or thumbnails by itself. Run the first two at the `images` stop, before you continue. Run the others after the preview, instead of a plain `render`:

```powershell
.\videoforge.cmd project sounds $film
.\videoforge.cmd project music $film
.\videoforge.cmd project publish $film
.\videoforge.cmd project thumbnails $film
.\videoforge.cmd project render $film
```

**Approve** on a shot is something else. It locks that shot so nothing can change it, and lasts until you unlock it.
