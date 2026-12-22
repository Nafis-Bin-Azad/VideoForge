# VideoForge

VideoForge turns a topic or a script into an illustrated, narrated film on your own Windows PC. It was built for *Drawn Origins*: 10 to 15 minute stick-figure explainers with 150 to 300 drawings and characters who look the same in every one.

Everything runs locally by default. Nothing is uploaded and nothing costs money unless you switch it on.

## Start

1. Double-click `Start_VideoForge.bat`. The studio opens in the browser.
2. Press **New production**, type a topic and pick **45-second test film**.
3. Allow online sources, add notes or paste a script. Then press **Create and start**.

`Stop_VideoForge.bat` shuts it down. `Create_Desktop_Shortcut.ps1` puts an icon on the desktop. The [user guide](docs/user-guide.md) walks through a whole film.

From PowerShell, in this folder:

```powershell
.\videoforge.cmd start
.\videoforge.cmd doctor
.\videoforge.cmd project create --title "Who taught the first humans to talk?" --minutes 1 --online-research --mode automatic --run
```

The last command makes a whole film without asking anything. More in [Workflows](docs/WORKFLOWS.md).

## What it does

| Step | Done by |
| --- | --- |
| Research | Public libraries such as Crossref, Europe PMC and OpenAlex, only if you allow it |
| Script and storyboard | Ollama on this PC, or a writer you choose |
| Narration | Kokoro, or Qwen3-TTS when you want to direct the mood |
| Characters, places and pictures | FLUX.2 Klein, FLUX 3 Image Klein or Z-Image, with a reference picture for everything that returns |
| Animation | Camera moves, scenes animated by code, or short AI clips |
| Checking | A local vision model compares each picture with its shot and redraws bad ones |
| Sound | Built-in effects and local background music |
| Editing | Storyboard, player and timeline with undo and saved versions |
| Export | 1080p to 2160p MP4, subtitles, chapters, separate sound tracks, a timeline for other editors and a zip of the project |
| YouTube page | Titles, description, tags and three thumbnails. You do the upload yourself. |

Pictures and clips can also be made without a film, one at a time or up to 200 in one job.

Two local engines do the drawing: Wan2GP and VideoForge's own ComfyUI. One queue makes sure they never run together. See [Models](docs/models.md).

Higgsfield is optional. Each cloud request shows the exact text and needs its own approval and credit limit.

## What you need

- Windows 11 and an NVIDIA card with 16 GB of memory. An RTX 5080 was used for testing.
- An existing [Wan2GP](https://github.com/deepbeepmeep/Wan2GP) installation with its models
- [Ollama](https://ollama.com) with a writing model, `qwen3:14b` unless you choose another, and one model that can look at pictures
- FFmpeg, Node.js and Python 3.11
- A Python environment with Kokoro. `VF_VOICE_PYTHON` sets its location. On this PC it is the one inside `C:\AI\LocalVideoStudio`, so do not remove that app without setting another.
- For FLUX 3 and LTX 2.5: the ComfyUI engine. [One-time setup](docs/models.md#set-up-the-comfyui-engine).

VideoForge finds what is already installed and does not copy models. `Check_VideoForge.ps1` checks the app itself. `.\videoforge.cmd doctor` checks the running studio with its engines and models. `Repair_VideoForge.ps1` rebuilds the app.

## Where things are kept

Films, media, exports, settings and the ComfyUI engine are in `C:\AI\VideoForgeStudio`. Set `VIDEOFORGE_STUDIO` to move them. The film list and all versions are in `backend\data`. Private media never belongs in this repository.

## Documentation

| For | Read |
| --- | --- |
| Making a film in the browser | [User guide](docs/user-guide.md) |
| Complete recipes to copy | [Workflows](docs/WORKFLOWS.md) |
| The command line | [CLI](docs/CLI.md) |
| Claude, Codex, Cursor and other agents | [Agents](docs/agents.md) |
| Your own programs | [API](docs/API.md) |
| Engines, models, licences | [Models](docs/models.md) |
| Using it from another place | [Remote use](docs/remote.md) |
| Paid cloud requests | [Higgsfield](docs/higgsfield.md) |
| Design, measurements and known limits | [Engineering report](docs/engineering-report.md) |
| Background | [Open source review](docs/open-source-audit.md), [VideoForge2 import](docs/migration.md), [earlier README](docs/legacy-readme.md) |

## Development

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q tests
```

```powershell
cd frontend
npm test
```

The API listens on `127.0.0.1:8003` and has no login. Never open it to a network or the internet.

## Licences

Each model has its own licence. Some limit commercial use, and some ask you to say that a film was made with AI. [Models](docs/models.md#licences-in-plain-words) explains them in plain words. Check the current terms before you publish.
