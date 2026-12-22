# User guide

This guide takes you from an empty studio to a finished film. Start with a 45-second test. A 12-minute film uses the same steps.

## Open the studio

Double-click `Start_VideoForge.bat`. It starts the local engine and opens <http://localhost:3000/studio>. Closing the browser tab does not stop a job. `Stop_VideoForge.bat` stops everything it started, and an unfinished job waits as paused until you resume it.

**This computer** on the home page shows whether the graphics card, voice, picture engine and Ollama are ready. If something is missing, run `Check_VideoForge.ps1`.

## 1. Create a film

Press **New production** and type the question the film answers.

| Choice | Advice |
| --- | --- |
| Format | **45-second test film** first. **Drawn Origins explainer** for the full 12 minutes. |
| Length and number of pictures | Three seconds per picture suits this style. |
| Who writes | Ollama is free and private. Claude and Codex usually know more, but use your own plan and receive the brief and script. |
| Look for sources online | Sends search phrases made from the topic to two research libraries. Without it, add your own notes. |
| I already have a script | Paste it. Your words are never changed. The studio plans the pictures around them. |
| Approval | **Guided** stops for you at chosen points. **Automatic** runs to the finished film. **Manual** runs only what you press. |

**Create and start** begins at once. **Create and look first** opens the project without running anything.

## 2. Check the script before anything else

Open the **Script** tab. Read all of it, because every later step depends on it.

- The local writer makes factual mistakes. Use the claim check, open the listed sources, and correct the lines yourself.
- Click a line to edit it. A changed line loses its old recording and is recorded again.
- To use another assistant, download the handoff file in **Assistants**, let it fill in the script, and bring back the result.

## 3. Approve the characters

In **Cast**, each character has a name, a description and one reference picture. Every drawing starts from that picture, so choose it carefully. You can redraw it, use your own picture, or choose a built-in figure that can also be animated by code. Use the character's name in picture descriptions.

## 4. Voice and sound

In **Sound**, choose the narrator and speed, and teach the voice how to say difficult words. You can also add music, which drops while someone speaks. Captions can appear line by line or word by word.

To use your own voice for a shot, choose **Use my recording** in the **Shot** tab.

## 5. Pictures

**Draw pictures** makes every missing one. You can go on editing while it works. In **Storyboard**, use the filters to find shots without a picture or with a problem.

| To do this | Use |
| --- | --- |
| Get a different drawing | **Draw again** |
| Keep the drawing but change something | **Change this picture**, for example "make him look worried" |
| Go back | **Earlier versions** in the Shot tab |
| Animate it with code | Set the picture to be animated by code, then choose who stands where and what they do |
| Make a short AI clip | **Turn into AI clip**. Draw a good picture first, because the clip starts from it. |
| Protect a shot | **Approve**. Nothing can change it until you unlock it. |

**Check pictures** compares each drawing with its description. **Fix flagged pictures** draws the bad ones again, at most twice. Look at them yourself too.

## 6. Edit

The timeline shows pictures, voice, words and extras.

- Drag an edge to change the length, or drag a shot to move it.
- **Split** divides a shot at the playhead.
- Camera moves, crossfades, titles, extra pictures and sound effects are in the **Shot** tab.
- Undo and redo work across the whole project. **History** brings back older versions.
- Press `?` for keyboard shortcuts.

## 7. Export

**Render preview** makes a small, quick version of the whole film. Watch it to the end, then press **Export**. Each export gets its own folder and never replaces an earlier one:

| File | Use |
| --- | --- |
| `film.mp4` | Upload this to YouTube |
| `captions.srt`, `captions.vtt` | Subtitles |
| `description.txt`, `chapters.txt` | Text for the video page |
| `timeline.otio` | Continue in another editor that reads OpenTimelineIO |
| Project zip | A complete copy. **Import project file** opens it again. |

If you used AI clips, say so when you publish. The LTX licence and YouTube both ask for it.

## Higgsfield

Local tools are always the default. To use a cloud model for one shot, choose Higgsfield as the way the picture is made. A window shows the exact text and asks for a credit limit. Nothing is sent before you approve it. If a cloud job is interrupted, check your Higgsfield history before you try again, because it may already have been charged. See [Higgsfield](higgsfield.md).

## When something goes wrong

| What you see | What to do |
| --- | --- |
| The studio engine is not running | Press start on the home page, or run `Start_VideoForge.bat` |
| Writing takes many minutes | Ollama is probably running without the graphics card. Run `ollama ps` during writing. If it says CPU, reinstall Ollama. |
| "Finished with gaps" | The message lists the shots that failed. Press the same button again to do only those. |
| The studio closed during a job | Open it and press **Resume**. Finished pictures and recordings are kept. |
| A character looks wrong | Check the name in the picture description and the shot's cast, then draw it again. Keep to two people in one picture. |
| Pictures are slow or fail | Close games and other programs that use the graphics card |
| An edit was refused | The shot is approved. Unlock it first. |

Failed jobs keep a log in `C:\AI\VideoForgeStudio\outputs\jobs`.

## Backups

Copy `C:\AI\VideoForgeStudio` and `backend\data` while the studio is stopped. For a single film, keep its project zip.
