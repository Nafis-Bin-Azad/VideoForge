"""Reference pictures for recurring characters, places and objects. Every later drawing is generated from these."""
import re

from video_forge import studio_providers as providers, studio_store as store
from video_forge.studio_render import import_asset
from video_forge.studio_store import View

MAX_VIEWS=16
PLAIN="centred on a plain flat cream background. No text, no letters, no labels, no extra figures, no panels."
FACES={"happy":"a wide warm smile and raised cheeks","worried":"raised inner eyebrows, a small tense mouth and hunched shoulders",
       "surprised":"wide open eyes, high eyebrows and an open round mouth"}
ANGLES=[("front","","seen straight from the front, looking at the viewer, full body from head to shoes, relaxed arms, neutral expression"),
        ("side","","seen exactly from the side in profile, facing right, full body from head to shoes, walking pose, neutral expression"),
        ("three-quarter","","turned three quarters to the right, full body from head to shoes, relaxed arms, neutral expression"),
        *(("front",name,f"head and shoulders only, seen from the front, with {face}") for name,face in FACES.items())]


def seed(item,extra=0):
    return (int(item.id[:7],16)+extra)%4294967295


def redraw(key):
    """Asking again for a finished picture should offer a different one."""
    return int(key[:7],16) if re.match(r"[a-f0-9]{7}",key) else 0


def folder(run):
    path=run.workdir()
    path.mkdir(parents=True,exist_ok=True)
    return path


# ---------------------------------------------------------------- character sheets

def styled(cut,style):
    """The film with another style text. still_task puts the style in front of every prompt by itself."""
    return cut.model_copy(update=dict(style=style.strip()))


def alone(cut):
    # "People" in the style is enough to draw the same person twice.
    return styled(cut,re.sub(r"\bpeople\b","person",cut.style,flags=re.I))


def sheet_task(cut,person):
    prompt=(f"Character design sheet drawing of exactly one character: {person.describe() or person.name}. "
            "Full body, standing, facing slightly right, relaxed arms, friendly neutral expression, head to shoes visible, "
            "centred on a plain flat cream background. Simple bold shapes that are easy to redraw. No text, no extra figures.")
    return providers.still_task(alone(cut)," ".join(prompt.split()),size="1024x1024",seed=seed(person,redraw(person.sheet)),important=True)


def design(run,cut,members,pin):
    """Pin one sheet per person. Existing sheets are replaced only when asked for by ID."""
    drawn=[p for p in members if p.rig]
    painted=[p for p in members if not p.rig]
    for person in drawn:
        from video_forge.studio_stage import portrait
        run.progress(5,f"Drawing {person.name}")
        path=folder(run)/"sheet.png"
        portrait(person.rig,path)
        pin(person,import_asset(run.pid,path,"visual",dict(provider="stage",rig=person.rig,cost_credits=0)))
    if painted:
        draw(run,painted,[sheet_task(cut,p) for p in painted],pin,"Designing characters")


def draw(run,items,tasks,pin,label):
    """One picture for each item. One that fails does not cost the others."""
    run.progress(10,label)
    errors=providers.wan_batch(run.pid,tasks,folder(run),
        lambda i,n,m:run.progress(100*(i+n/max(1,m))/len(tasks),f"{label} · {items[i].name}"),
        lambda i,key:pin(items[i],key),run.poll)
    if errors:
        raise ValueError(f"{items[next(iter(errors))].name}: {next(iter(errors.values()))}")


# ---------------------------------------------------------------- more views of a character

def view_task(run,cut,person,index):
    view,expression,pose=ANGLES[index]
    prompt=(f"{person.name}, {pose}. Exactly one character. Keep the head shape, hair, clothes, colours and line style of image 1. {PLAIN}")
    old=next((v.asset for v in person.views if (v.view,v.expression)==(view,expression)),"")
    sheet=providers.Ref(str(store.media(run.pid,person.sheet)),name=person.name,look=person.describe(),kind="character")
    return providers.still_task(alone(cut)," ".join(prompt.split()),refs=[sheet],size="1024x1024",
                                seed=seed(person,index+1+redraw(old)),edit=False)


def merged(old,new):
    """New views replace the same view. Everything the user added by hand stays."""
    fresh={(v.view,v.expression) for v in new}
    return [*new,*(v for v in old if v.pose or (v.view,v.expression) not in fresh)][:MAX_VIEWS]


def views(run,cut,characters,pin):
    """Front, side and three-quarter views and three expressions, all drawn from the approved sheet.
    pin(person, views) receives the complete new list once per person."""
    missing=[p.name for p in characters if not p.sheet]
    if missing:
        raise ValueError(f"{', '.join(missing)} need{'s' if len(missing)==1 else ''} a character sheet first")
    jobs=[(p,i) for p in characters for i in range(len(ANGLES))]
    if not jobs:
        return
    tasks=[view_task(run,cut,p,i) for p,i in jobs]
    found={p.id:{} for p in characters}
    pinned=set()
    def save(person):
        if person.id not in pinned and found[person.id]:
            pinned.add(person.id)
            pin(person,merged(person.views,[v for _,v in sorted(found[person.id].items())]))
    def keep(n,key):
        person,i=jobs[n]
        found[person.id][i]=View(asset=key,view=ANGLES[i][0],expression=ANGLES[i][1],model=str(tasks[n].get("model_type",""))[:80],
                                 seed=tasks[n].get("seed",0))
        if len(found[person.id])==len(ANGLES):
            save(person)
    run.progress(5,"Drawing character views")
    errors=providers.wan_batch(run.pid,tasks,folder(run),
        lambda i,n,m:run.progress(100*(i+n/max(1,m))/len(tasks),f"{jobs[i][0].name} · view {jobs[i][1]+1} of {len(ANGLES)}"),
        keep,run.poll)
    # Views that did work are kept even when another one failed.
    for person in characters:
        save(person)
    if errors:
        person,i=jobs[next(iter(errors))]
        raise ValueError(f"{person.name}, {ANGLES[i][1] or ANGLES[i][0]} view: {next(iter(errors.values()))}")


WALK=re.compile(r"\b(?:walk|stroll|run|march|creep|sneak|sprint|stride|tiptoe|trudge|limp|jog)(?:s|es|ning|ing|ped|ed)?\b|\b(?:from the side|in profile|side view)\b",re.I)
CLOSE=re.compile(r"\b(?:close-?up|face fills|head and shoulders)\b",re.I)
MOODS={"happy":r"smil\w*|laugh\w*|grin\w*|happy|happily|proud\w*|delight\w*|cheer\w*|joy\w*|reliev\w*",
       "worried":r"worr\w*|nervous\w*|anxious\w*|afraid|scared|frighten\w*|fear\w*|uneasy|sad\w*",
       "surprised":r"surpris\w*|shock\w*|astonish\w*|gasp\w*|amaz\w*|stunned|startled"}


def pick_view(character,shot):
    """The one picture that helps this shot most: the sheet, unless the text clearly asks for a profile or a face.
    It replaces the sheet and never adds a reference, because every reference costs time on every shot."""
    scene=shot.prompt or shot.line
    if not character.views or len(scene)>4000:
        return character.sheet
    if len(shot.cast)>1:
        # With company, only a sentence about this person counts. A camera remark belongs to everybody.
        about=[s for s in re.split(r"(?<=[.!?;])\s+",scene) if re.search(rf"\b{re.escape(character.name)}\b",s,re.I)]
        others=re.search(r"\b(?:and|while|as)\b"," ".join(about),re.I)
        action="" if others else " ".join(about)
    else:
        action=scene
    if CLOSE.search(scene):
        for mood,words in MOODS.items():
            if re.search(rf"\b(?:{words})\b",action,re.I):
                for view in character.views:
                    label=view.expression.strip().lower()
                    if label and (label==mood or re.search(rf"\b(?:{words})\b",label,re.I)):
                        return view.asset
        return character.sheet
    if WALK.search(action):
        return next((v.asset for v in character.views if v.view=="side" and not v.expression),character.sheet)
    return character.sheet


# ---------------------------------------------------------------- places, props, maps, objects

FRAMES={"place":("16:9","1344x768","Wide view of one empty place","The whole place is visible, with clear landmarks that are easy to recognise. Nobody is there."),
        "map":("16:9","1344x768","A simple hand-drawn map","Clear land and water shapes seen from above. Nobody is there. No place names."),
        "prop":("1:1","1024x1024","One single prop","The whole thing is visible, alone, "+PLAIN),
        "object":("1:1","1024x1024","One single object","The whole thing is visible, alone, "+PLAIN)}


def unpeopled(style):
    """A style that mentions people puts strangers into every object and landscape."""
    parts=[x.strip() for x in re.split(r"[,.]",style)]
    return ", ".join(x for x in parts if x and not re.search(r"stick|people|person|characters?|figures?|faces?|heads?|limbs",x,re.I))


def element_task(run,cut,item):
    aspect,size,what,rule=FRAMES[item.kind]
    prompt=f"{what}: {item.name}. {item.look} {rule} No people, no writing, no letters."
    return providers.still_task(styled(cut,unpeopled(cut.style))," ".join(prompt.split()),size=size,seed=seed(item,redraw(item.sheet)),aspect=aspect,edit=False)


def elements(run,cut,items,pin):
    """One reference picture for each recurring place, prop, map or object."""
    if items:
        draw(run,items,[element_task(run,cut,e) for e in items],pin,"Drawing places and objects")
