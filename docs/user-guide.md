# User guide

This guide takes you from an empty studio to a finished film. Start with a 45-second test. A 13-minute film uses the same steps.

## Open the studio

Double-click `Start_VideoForge.bat`. It starts the local engine and opens the studio in your browser at <http://localhost:3000/studio>. Closing the browser tab does not stop a job. `Stop_VideoForge.bat` stops everything it started. An unfinished job then waits as paused until you resume it.

## Find your way

On the left are the places that are always there:

| Place | What it is for |
| --- | --- |
| **Dashboard** | Your films, what is running, and whether this computer is ready |
| **Picture studio** | Pictures without a film: one, several, a JSON list, or a change to a picture |
| **Video studio** | Short clips without a film |
| **Characters** | Your library of people, places, props, maps and objects |
| **Asset library** | Everything that was made or added. Search it, compare results, add them to a film. |
| **Models** | What can draw, animate and speak here, how fast, and under which licence |
| **Queue** | All jobs. Pause, resume, stop or repeat them. |
| **Settings** | Writers, assistants, restart, and what happens after a crash |

Inside a film there are nine workspaces: **Research**, **Script**, **Storyboard**, **Characters**, **Audio**, **Timeline**, **YouTube**, **History** and **Look**. A number beside a name shows how much is still open there.

If something is missing on the Dashboard, run `.\videoforge.cmd doctor` in PowerShell. It names the problem.

## 1. Create a film

Press **New production** and type the question the film answers.

| Choice | Advice |
| --- | --- |
| Format | **45-second test film** first. **Drawn Origins explainer** for 12 minutes with the characters Ori and Una. |
| Characters | Invent them from the story, start with none, type your own, or copy them from the library. |
| Length and number of pictures | One picture every 3 to 5 seconds suits this style. For 13 minutes that is 150 to 250. |
| Speed or quality | **Balanced** is right for most films. **Draft** is for quick tests. |
| Who writes | Ollama is free and private. Claude and Codex use your own plan. OpenRouter, Gemini and Groq need a key in **Settings**. All of them except Ollama receive your topic, notes and script. |
| Look for sources online | Sends search phrases made from the topic to public research libraries. Without it, add your own notes. |
| I already have a script | Paste it. Your words are never changed. The studio plans the pictures around them. |
| Approval | **Pause at checkpoints** stops for you. **Automatic** runs to the finished film, page text and thumbnails. **I run each step** does only what you press. |

**Create and start** begins at once. **Create and look first** opens the film without running anything.

In a film, **Start production** or **Continue production** does everything that is still missing. **Run a step** does a single step. When a checkpoint is reached, look at the result and press **Approve and continue**.

## 2. Check the facts and the script first

Every later step depends on these two workspaces.

**Research** holds your notes, the sources found, claims and suggested angles. Look at claims marked **Doubtful**. Remove them, or press **I checked it, it is right**. Choose an angle before the script is written.

**Script** holds the narration.

- The local writer makes factual mistakes. Use **Check claims**, open the listed sources, and correct the lines yourself.
- Click a line to edit it. A changed line loses its recording and has to be recorded again.
- To use another assistant, press **Download handoff**, let it fill in the script, and use **Bring back result**.

## 3. Approve the characters, places and objects

In **Characters**, each person has a name, a description and one design. Every drawing starts from that picture, so choose it carefully. You can draw it again, use your own picture, or choose a built-in figure that can also be animated by code. **Make views** adds other sides and expressions.

Add the village, the map or the old radio under **Places and objects** if it appears more than once.

The **Style Bible** has short rules for every picture: lines, colours, light and what must never appear.

Use the names in picture descriptions. Save people you want to keep with **Save to library**. A film works with a copy, so changing it there does not change the library.

## 4. Pictures

In **Storyboard**, draw the missing pictures. You can go on editing while the studio works. Filters show shots without a picture or with a problem. Select several shots to change them together.

| To do this | Use |
| --- | --- |
| Get a different drawing | **Draw again** |
| Keep the drawing but change something | **Change this picture**, for example "make him look worried" |
| Go back | **Earlier versions** in the shot |
| Use the best model for one picture | Mark the shot as important, or choose a model for it |
| Animate it with code | Set the shot to **Animated by code**, then choose who stands where and what they do |
| Make a short AI clip | **Turn into AI clip**. Draw a good picture first, because the clip starts from it. |
| Circle, underline or point at something | **Add a mark** |
| Protect a shot | **Approve**. Nothing can change it until you unlock it. |

The studio compares each drawing with its description and redraws bad ones, at most twice. It misses things, so look at the pictures yourself.

## 5. Voice, music and sound

In **Audio** you choose the narrator and speed, and teach the voice how to say difficult words.

- **Kokoro** is fast. **Qwen3** follows a delivery such as "quiet and amazed". Set it for the film here, or for one line in **Script**.
- **Make music** composes one quiet piece as long as the film. It gets softer while someone speaks. You can use your own music instead.
- **Place effects for me** adds a few built-in sounds, such as fire or footsteps. You can also add them to a shot yourself.
- Captions can appear line by line or word by word.

To use your own voice for a shot, choose **Use my recording** in the shot. **Clean the recording** lowers hiss and rumble.

## 6. Edit

The **Timeline** shows pictures, voice, words, music and effects.

- Drag an edge to change the length, or drag a shot to move it.
- **Split at the playhead** divides a shot.
- Camera moves, transitions, titles, extra pictures and sounds are in the shot's settings.
- Undo and redo work across the whole film. **History** brings back older versions.
- Press `?` for keyboard shortcuts.

## 7. YouTube page and export

In **YouTube**, let the studio write title ideas, a description with chapters and sources, and tags. Make three thumbnails, change their words and choose one. The studio never uploads anything.

**Render preview** makes a small, quick version. Watch it to the end, then press **Export**.

Each export gets its own folder in `C:\AI\VideoForgeStudio\outputs` and never replaces an earlier one:

| File | Use |
| --- | --- |
| `film.mp4` | Upload this |
| `publish.txt` | Titles, description and tags to paste |
| `thumbnail`, `thumbnails` | The chosen thumbnail, and all of them |
| `captions.srt`, `captions.vtt` | Subtitles |
| `voice.wav`, `music.wav`, `effects.wav` | Separate sound tracks |
| `timeline.otio` | Continue in another editor that reads OpenTimelineIO |
| Everything (zip) | A complete copy. **Import project file** on the Dashboard opens it again. |

The page text already says that AI was used. Keep that line. Some model licences and YouTube ask for it. See [Licences](models.md#licences-in-plain-words).

## Higgsfield

Local tools are always the default. To use a cloud model for one shot, choose Higgsfield as the way the picture is made. A window shows the exact text and asks for a credit limit. Nothing is sent before you approve it. If a cloud job is interrupted, check your Higgsfield history before you try again, because it may already have been charged. See [Higgsfield](higgsfield.md).

## When something goes wrong

| What you see | What to do |
| --- | --- |
| The studio engine is not running | Press **Start the engine**, or run `Start_VideoForge.bat` |
| Writing takes many minutes | Ollama is probably running without the graphics card. Run `ollama ps` while it writes. If it says CPU, restart or reinstall Ollama. |
| "Finished with gaps" | The message lists the shots that failed. Run the same step again to do only those. |
| The studio closed during a job | Open **Queue** and press **Resume**. Finished pictures and recordings are kept. |
| A model is not ready | Open **Models**. It says what is missing: a file, a licence or the engine. |
| "Paused: the graphics card is at …" | It continues by itself after cooling down. If this happens often, clean the fans or choose **Low VRAM**. |
| Too little graphics memory | Close games and other programs that use the graphics card |
| A character looks wrong | Check the name in the picture description and who is in the shot, then draw it again. Keep to two people in one picture. |
| An edit was refused | The shot is approved. Unlock it first. |

Failed jobs keep a log in `C:\AI\VideoForgeStudio\outputs\jobs`.

If the disk gets full, you can delete old export folders in `outputs`. The folder `cache` only makes rendering faster and may be deleted while the studio is stopped. Never delete `projects`.

## Backups

Copy `C:\AI\VideoForgeStudio` and `backend\data` while the studio is stopped. You can leave out its `engines` folder, which is large and can be set up again. For a single film, keep its project zip.
