# VideoForge

VideoForge turns a topic or a script into an illustrated, narrated film on your own Windows PC. It was built for *Drawn Origins*: 10 to 15 minute stick-figure explainers with 200 to 300 drawings and two characters who look the same in every one.

Everything runs locally by default. Nothing is uploaded and nothing costs money unless you switch it on.

## Start

1. Double-click `Start_VideoForge.bat`. The studio opens at <http://localhost:3000/studio>.
2. Choose **New production**, type a topic and pick **45-second test film**.
3. Allow online sources, add notes or paste a script. Then press **Create and start**.

`Stop_VideoForge.bat` shuts it down. `Create_Desktop_Shortcut.ps1` puts an icon on the desktop. The [user guide](docs/user-guide.md) walks through a whole film.

## What it does

| Step | Done by |
| --- | --- |
| Research | Crossref and Europe PMC, only if you allow it |
| Script and storyboard | Ollama on this PC, or your own Claude Code or Codex sign-in |
| Narration | Kokoro, with real word timings for captions |
| Characters and pictures | FLUX.2 Klein 4B through Wan2GP, with a pinned reference sheet for each character |
| Animation | Characters animated by code, camera moves, or LTX-2.3 clips |
| Checking | A vision model compares each picture with its shot and redraws the bad ones |
| Editing | Storyboard, player and timeline with undo and saved versions |
| Export | 1080p MP4, or up to 2160p, plus subtitles, chapters, an OpenTimelineIO file and a zip of the whole project |

Higgsfield is optional. Each cloud request shows the exact text and needs its own approval and credit limit.

## What you need

- Windows 11 and an NVIDIA card with 16 GB of memory. An RTX 5080 was used for testing.
- An existing [Wan2GP](https://github.com/deepbeepmeep/Wan2GP) installation with its models
- [Ollama](https://ollama.com) with `qwen3.5:9b`, running on the graphics card
- FFmpeg, Node.js and Python 3.11
- A Python environment with Kokoro. `VF_VOICE_PYTHON` sets its location.

VideoForge finds what is already installed and does not copy models. `Check_VideoForge.ps1` reports what is missing. `Repair_VideoForge.ps1` rebuilds the app.

## Where things are kept

Films, media, exports, benchmarks and backups are in `C:\AI\VideoForgeStudio`. Set `VIDEOFORGE_STUDIO` to move them. The code never belongs there, and private media never belongs in this repository.

## Documentation

- [User guide](docs/user-guide.md)
- [Use it from Claude, Codex, Cursor or Muse](docs/agents.md)
- [Higgsfield](docs/higgsfield.md)
- [Engineering report: design, measurements and known limits](docs/engineering-report.md)
- [Open source review](docs/open-source-audit.md)
- [How VideoForge2 projects were brought over](docs/migration.md)
- [Earlier README](docs/legacy-readme.md)

## Development

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q tests
```

```powershell
cd frontend
npm test
```

The API listens on `127.0.0.1:8003` and refuses requests from other websites. Do not expose it to a network.

## Model licences

FLUX.2 Klein 4B, Z-Image and Kokoro are Apache-2.0. LTX-2.3 has its own licence: commercial use has a revenue limit and generated clips must be disclosed as AI-made. FLUX.2 dev and Klein 9B are not used because their licences do not allow commercial work. Check the current terms before you publish.
