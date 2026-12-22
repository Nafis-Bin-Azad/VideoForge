"""Import verified demo inputs into a new editable project and export its package."""
import asyncio
import json
import wave

from video_forge.database import init_db, close_db
from video_forge.studio_store import ROOT, Cut, Shot, save, setup
from video_forge.studio_render import render, import_asset

LINES = [
    "Imagine you spot a hungry lion in the tall grass. Your friend is about to walk straight toward it. There is just one problem. Neither of you has a word for lion.",
    "You could point. But what does your friend see? A tree, a bird, or the danger hiding underneath?",
    "Now add a wide-eyed stare, a sharp sound, and a hand held up to stop. Together, the clues change what that pointing finger means.",
    "We cannot replay the first conversation. But even today, a glance and a gesture can tell a whole story before anyone says a word.",
]
BEATS = ["A lion in the grass", "What did you mean?", "A warning", "Before words"]


async def main():
    await init_db()
    await close_db()
    setup()
    root=ROOT/"outputs"/"demo"
    cut=Cut(title="Before words · Drawn Origins", bible="Two ink figures in red and teal. A lion waits beside an acacia tree.", sources="Original illustrative thought experiment. No historical reconstruction.")
    for i,line in enumerate(LINES):
        with wave.open(str(root/f"voice/{i:03}.wav")) as w:
            duration=w.getnframes()/w.getframerate()
        cut.shots.append(Shot(line=line,chapter=BEATS[i],duration=duration,prompt=BEATS[i]))
    if (root/"project.json").exists():
        raise FileExistsError("Demo already imported. Open its existing cut in Studio.")
    draft=save(cut)
    pid=draft["id"]
    for i,s in enumerate(cut.shots):
        s.visual=import_asset(pid,root/f"clips/{i:03}.mp4","visual",dict(provider="animate_origins",model="Z-Image Turbo" if i in (0,2) else "vector artwork",seed=42))
        s.audio=import_asset(pid,root/f"voice/{i:03}.wav","audio",dict(provider="Kokoro-82M",voice=cut.voice))
    project=save(cut,pid,draft["revision"])
    key=render(pid,project["revision"],cut,False,lambda n,s:print(n,s,flush=True))
    project["export"]=key
    (root/"project.json").write_text(json.dumps(project,indent=2),encoding="utf8")
    print(ROOT/"outputs"/pid/key/"film.mp4")


if __name__=="__main__":
    asyncio.run(main())

