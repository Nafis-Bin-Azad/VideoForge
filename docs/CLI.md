# Command line

`videoforge` controls the running studio. It uses the same queue as the browser, so both can be open at once.

```powershell
.\videoforge.cmd start
.\videoforge.cmd doctor
```

`videoforge.cmd` is in the VideoForge folder and also works from other folders with its full path. Add `--help` after any command to see its options.

## For scripts and agents

- Put `--json` **before** the command: `.\videoforge.cmd --json project list`. The result goes to standard output, progress and errors go to standard error.
- Commands that start a job wait until it ends. Add `--no-wait` to get the job back at once. Ctrl+C only stops watching. The job goes on.
- Name a film by its id, the first 6 or more characters of its id, or its exact title.
- Name a shot by its number, counted from 1, or by its id.
- Give JSON as a file. Quotes inside a PowerShell argument are easily lost.

| Exit code | Meaning |
| --- | --- |
| 0 | Done. **Read `message` too.** A job with failed shots also ends with 0, and its message starts with `Finished with gaps`. |
| 1 | Not possible. The error says why. |
| 2 | Wrong option or unreadable file |
| 3 | The studio is not running |
| 4 | The job failed or was cancelled |
| 5 | The job is waiting for you: `review` or `paused` |

For readable accents and symbols in PowerShell, run this once per window:

```powershell
[Console]::OutputEncoding = [Text.UTF8Encoding]::new()
```

## Studio

| Command | What it does |
| --- | --- |
| `start` | Starts the studio if it is not running. `--minutes` sets how long to wait. |
| `doctor` | Checks the studio, graphics card, disk, FFmpeg, models and writers. Ends with 1 if something is missing. |
| `mcp` | Runs the MCP server for an assistant. See [Agents](agents.md). |

## Films

`project create` makes a film from options, a JSON file, or both. Options win over the file.

```powershell
.\videoforge.cmd project create --title "Why do we dream?" --minutes 6 --online-research
.\videoforge.cmd project create --spec examples\project.json --title "Who invented the door?" --sources notes.txt
```

| Option | Meaning |
| --- | --- |
| `--title` | Topic or title. You can also write it without an option name: `project create "Why do we dream?"`. Needed unless the file has one. |
| `--preset` | Format. The default is `ink-explainer`. Others: `drawn-origins`, `test-film`, `history`, `business`, `science`, `biography`, `short`. |
| `--minutes`, `--shots` | Length, and number of pictures. Without `--shots` the format decides, up to 300. |
| `--sources` | Text file with your notes and sources |
| `--script` | Text file with one narrated shot per line |
| `--online-research` | Allows public searches for the topic |
| `--mode` | `automatic`, `guided` or `manual` |
| `--performance` | `draft`, `fast`, `balanced`, `high`, `low_vram` or `cloud_hybrid` |
| `--spec` | JSON file. [examples/project.json](../examples/project.json) shows the fields. Replace its placeholder text in `sources` first. |
| `--run` | Makes the whole film right away |

Other film commands take the film as their first argument:

| Command | What it does |
| --- | --- |
| `project list` | All films |
| `project show FILM` | Settings. `--full` adds every shot. |
| `project edit FILM --input changes.json` | Changes settings, shots and characters. See below. |
| `project research FILM` | Collects sources and writes claims and angles. Needs online research. |
| `project script FILM` | Writes the script for an empty film |
| `project verify FILM` | Compares the script with its sources |
| `project storyboard FILM` | Plans pictures, cast, camera and sounds for shots without a picture description |
| `project cast FILM` | Draws missing character sheets |
| `project narrate FILM` | Records missing narration |
| `project generate FILM` | Draws missing pictures |
| `project check FILM` | Looks at new pictures and notes problems |
| `project fix FILM` | Redraws pictures with noted problems, at most twice |
| `project animate FILM` | Makes the clips for shots marked as clips |
| `project sounds FILM` | Places built-in sound effects |
| `project music FILM` | Composes background music. `--wish` describes the mood. |
| `project preview FILM` | Small, quick version |
| `project render FILM` | Final film with subtitles, sound tracks and package |
| `project publish FILM` | Titles, description and tags. Nothing is uploaded. |
| `project thumbnails FILM` | Three thumbnails. `--wish` says what to show and which words to put on them. |
| `project produce FILM` | Everything that is still missing, in order |
| `project resume FILM` | The same as `produce`. Use it after an interruption or to pass a checkpoint. After the preview checkpoint use `render`. |
| `project export-storyboard FILM` | The storyboard as JSON |

`storyboard`, `narrate`, `generate`, `check`, `fix`, `animate`, `sounds` and `preview` accept `--shots 4,9,12`. With `generate`, `narrate` and `animate`, chosen shots are made again even if they are finished. `preview` plays everything from the first to the last chosen shot.

A file for `project edit` has any of these three parts. `people` changes characters.

```json
{
  "cut": {"checkpoints": ["script", "images"], "captions": "words"},
  "shots": {"SHOT_ID": {"line": "Do not move.", "pause": 0.5}},
  "people": {"CHARACTER_ID": {"clothing": "ochre tunic, red scarf"}}
}
```

`project views` draws side views and expressions of the characters, `project elements` draws the recurring places and objects, and `project upscale` enlarges finished pictures.

## One shot

```powershell
.\videoforge.cmd scene show "Why do we dream?" 12
.\videoforge.cmd scene regenerate "Why do we dream?" 12 --change "make the night sky darker"
.\videoforge.cmd scene regenerate "Why do we dream?" 12 --prompt "Close-up. A stick figure sleeps with one eye open."
.\videoforge.cmd scene regenerate "Why do we dream?" 12 --what voice
```

`--change` keeps the picture and changes one thing. `--prompt` writes a new description. `--what` is `picture`, `clip` or `voice`. `--model` sets a model for this shot. The old picture is kept as an earlier version.

## Pictures and clips without a film

```powershell
.\videoforge.cmd image generate "A fox under a street lamp" --count 3 --aspect 1:1 --size large --out C:\Temp\fox
.\videoforge.cmd image generate "Make the umbrella red" --reference street.png --edit --out C:\Temp\fox
.\videoforge.cmd image batch --input examples\storyboard.json --out C:\Temp\storyboard
.\videoforge.cmd video generate "The fox looks up. The camera stays still." --image fox.png --seconds 4 --out C:\Temp\fox
```

- `image generate`: `--model`, `--aspect` (`16:9`, `9:16`, `1:1`, `4:3`), `--size` (`draft`, `standard`, `large`), `--seed`, `--steps`, `--negative`, `--style`, `--reference` (repeat it for more pictures), `--edit`, `--count` up to 20, `--out`.
- `image batch`: up to 200 pictures from a [JSON file](WORKFLOWS.md#many-pictures-from-a-json-file).
- `video generate`: `--image` for the first frame, `--end-image` for the last, `--model`, `--seconds` 2 to 10, `--seed`, `--aspect`, `--out`.

`--out` saves copies as `001.png`, `002.png` and so on. The originals stay in the studio's asset library. Without `--style` a picture has no fixed drawing style.

## Models

```powershell
.\videoforge.cmd models list --kind image
.\videoforge.cmd models show flux3_klein
.\videoforge.cmd models install qwen3_tts_customvoice
.\videoforge.cmd models benchmark flux2_klein_4b --repeats 3
```

`--kind` is `image`, `video`, `voice`, `music` or `cloud`. `models install --accept-license` accepts a special licence. **Only the owner may decide that.** Read the terms in [Models](models.md#licences-in-plain-words) first. `models benchmark --all-installed` times every model that is ready.

## Queue

```powershell
.\videoforge.cmd jobs list --status active
.\videoforge.cmd jobs show JOB_ID --wait
.\videoforge.cmd jobs resume JOB_ID
```

`jobs pause`, `jobs resume`, `jobs cancel` and `jobs retry` take a job id. `active` means queued, running, pausing, cancelling and paused. Several statuses can be joined with commas. [All statuses](agents.md#jobs).

## Settings for a folder

A file named `videoforge.json` in the current folder gives defaults for `project create`, `image` and `video`. See [examples/videoforge.json](../examples/videoforge.json). Its `image` values win over the shared values at the top of a batch file.

`VIDEOFORGE_API` points the command line at another local address. The default is `http://127.0.0.1:8003`.

## The older command

`video-forge`, with a hyphen, is the command line of the first VideoForge. It is kept for `agent-loop`, `nightly-run` and `morning-report`. It uses its own pipeline and job list, so its work does not appear in the studio. Use `videoforge` for films.
