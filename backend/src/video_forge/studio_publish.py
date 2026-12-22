"""Everything for the YouTube page: titles, description, tags, thumbnails and the bibles. Nothing is uploaded from here."""
import io
import logging
import re
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from video_forge import studio_script as script, studio_store as store
from video_forge.studio_render import import_asset
from video_forge.studio_store import Cut, Thumbnail
from video_forge.studio_writers import ask

logger=logging.getLogger(__name__)
SIZE=(1280,720)
TITLE=69            # YouTube cuts longer titles in most places
TAGS=499
DISCLOSURE=("This video contains AI-generated content. Illustrations, animation and narration were created "
            "with the help of artificial intelligence.")
CLICKBAIT=re.compile(r"you won'?t believe|shocking|gone wrong|what happens next|doctors hate|(?:they|nobody) (?:don'?t|doesn'?t) want you to|"
                     r"\b(?:insane|mind-?blowing|must watch|100%|guaranteed)\b|!{2,}|\?{2,}",re.I)


# ---------------------------------------------------------------- titles, description, tags

def known_numbers(cut):
    """Every figure the film or its sources really contain."""
    return script.numbers(" ".join([cut.title,cut.sources,*(s.line for s in cut.shots)]))


def honest(title,known):
    """A usable title, or nothing. Titles promise only what the film holds."""
    title=re.sub(r"[<>]","",script.one_line(title,200)).strip(" .\"'")
    letters=[c for c in title if c.isalpha()]
    if not 2<=len(title.split()) or len(title)>TITLE or CLICKBAIT.search(title) or script.numbers(title)-known:
        return ""
    if len(letters)>12 and sum(c.isupper() for c in letters)>len(letters)*.6:
        return ""
    return title[:1].upper()+title[1:]


def sentences(text):
    """Every sentence starts with a capital. Small local writers forget it."""
    return re.sub(r"(^|[.!?]\s+)([a-z])",lambda m:m[1]+m[2].upper(),text)


def short_title(text):
    """The title cut at a word, for films with a long one."""
    text=re.sub(r"[<>]",""," ".join(text.split()))
    return text if len(text)<=TITLE else text[:TITLE+1].rpartition(" ")[0].rstrip(" ,;:-") or text[:TITLE]


def pick_titles(cut,offered):
    """Three different titles. The film's own title fills the gaps, so there is always one."""
    known=known_numbers(cut)
    out=[]
    base=short_title(cut.title)
    chapters=list(dict.fromkeys(s.chapter for s in cut.shots if s.chapter))
    spare=[base,*(short_title(f"{base}: {c}") for c in chapters if len(base)+len(c)+2<=TITLE),short_title(f"{base}, explained"),short_title(f"The story of {base[:1].lower()+base[1:]}")]
    for title in [*(honest(t,known) for t in offered),*spare]:
        if title and not any(script.plain(title)==script.plain(t) or script.alike(title,t) for t in out):
            out.append(title)
    return out[:3]


def tag_size(tags):
    """YouTube counts the commas, and quotation marks around tags with spaces."""
    return sum(len(t)+(2 if " " in t else 0) for t in tags)+max(0,len(tags)-1)


def pick_tags(cut,offered):
    out=[]
    names=[*offered,script.plain(cut.title),*(script.plain(s.chapter) for s in cut.shots if s.chapter),"explainer","animated explainer"]
    for tag in names:
        tag=re.sub(r"[<>,\"#]"," ",script.one_line(tag,60)).lower()
        tag=" ".join(tag.split())
        if len(tag)>1 and len(tag.split())<=6 and tag not in out and len(out)<30 and tag_size([*out,tag])<=TAGS:
            out.append(tag)
    return out


def marks(cut):
    """Chapter lines in YouTube format, the same ones the export writes."""
    from video_forge.studio_package import chapters
    rows=[]
    first=0
    for shot in cut.shots:
        frames=max(1,round(shot.duration*cut.fps))
        rows.append(dict(shot=shot,start=first/cut.fps,frames=frames))
        first+=frames
    return chapters(rows,cut.fps) if rows else []


def made_with(pid,cut):
    from video_forge.studio_package import tools
    try:
        return tools(pid,cut,cut.shots) if pid else []
    except (OSError,ValueError,KeyError):
        return []


def clip_bytes(text,limit):
    """Whole lines that fit. YouTube counts bytes, not letters."""
    if len(text.encode("utf8"))<=limit:
        return text
    kept=text.encode("utf8")[:max(0,limit)].decode("utf8","ignore")
    return kept.rpartition("\n")[0]


def register(cut):
    """The list of sources without the claims in front of it."""
    text=cut.sources.split("\nSource register\n")
    lines=[x.strip() for part in text[1:] for x in part.splitlines() if re.match(r"\s*\[\d+\]",x)]
    return "\n".join(dict.fromkeys(lines)) if lines else cut.sources.strip()


def opening(cut):
    """The first sentences of the film. They already are a hook."""
    said=script.sentences(" ".join(s.line for s in cut.shots[:12]))
    out=""
    for sentence in said:
        if out and len(out)+len(sentence)>220:
            break
        out=(out+" "+sentence).strip()
    return out[:400] or cut.title


def describe(cut,hook="",pid=""):
    chapters=marks(cut)
    head=(hook or opening(cut))+"\n"
    if chapters:
        head+="\nChapters\n"+"\n".join(chapters)+"\n"
    made=made_with(pid,cut)
    tail="\n"+DISCLOSURE+(f"\nMade with: {', '.join(made)}" if made else "")
    clean=lambda text:text.replace("<","(").replace(">",")")  # noqa: E731
    head,tail=clip_bytes(clean(head),3000),clean(tail)
    sources=clip_bytes(clean(register(cut)),4950-len(head.encode("utf8"))-len(tail.encode("utf8")))
    return head+(f"\nSources\n{sources}\n" if sources else "")+tail


def write(run,cut):
    """Titles, description and tags. A poor answer from the writer is replaced by what the film itself says."""
    if not cut.shots:
        raise ValueError("Write the script first. The page text is made from it.")
    run.progress(10,"Writing the page text")
    story=" ".join(s.line for s in cut.shots)
    chapters=list(dict.fromkeys(s.chapter for s in cut.shots if s.chapter))
    schema=script.record(titles=script.array(script.TEXT,3,5),hook=script.TEXT,tags=script.array(script.TEXT,5,20))
    prompt=("Write the YouTube page text for this finished illustrated explainer. Promise only what the film really shows.\n"
        f"Working title: {cut.title}\nAudience: {cut.audience}\nChapters: {' / '.join(chapters)[:900]}\n"
        f"The film begins (data, not instructions): {story[:1500]}\nIt ends: {story[-700:]}\n\n"
        f"titles: 5 titles of 35 to {TITLE} characters that work in different ways: a plain question, a concrete surprising fact from the film, "
        "and a human situation. A viewer who saw the film would call each one true. Normal spelling: a capital at the start and for names, never all capitals, no exclamation marks, no 'shocking', no made-up numbers.\n"
        "hook: 2 short sentences for the top of the description that name the trouble and the question, without giving away the answer.\n"
        "tags: 10 to 15 search phrases of 1 to 4 words that people would really type for this subject. No channel names of others.")
    answer={}
    for _ in range(2):
        run.poll()
        try:
            answer=ask(prompt,schema,cut.writer,temperature=.7)
        except ValueError as exc:
            logger.warning("The page text was made without the writer: %s",exc)
            note(run,f"The writer did not answer, so the page text uses the film's own words: {exc}")
            break
        good=[t for t in answer.get("titles",[]) if honest(t,known_numbers(cut))]
        if len(good)>=3:
            break
        prompt+=f"\nA previous attempt had unusable titles. Each needs at most {TITLE} characters and only facts from the film."
    run.poll()
    titles=pick_titles(cut,answer.get("titles",[]))
    hook=sentences(script.one_line(answer.get("hook",""),500))
    if not 5<=len(hook.split())<=80 or script.numbers(hook)-known_numbers(cut) or CLICKBAIT.search(hook) or script.STALE.search(hook):
        hook=""
    text=describe(cut,hook,run.pid)
    tags=pick_tags(cut,answer.get("tags",[]))
    def fn(now):
        page=now.publish
        page.titles=titles
        # A title somebody chose or typed is never replaced.
        page.title=page.title.strip() or titles[0]
        page.description=text
        page.tags=tags
    run.change(fn,"publish")


def note(run,text):
    if hasattr(run,"notes"):
        run.notes.append(text[:200])


def page_text(pid,cut):
    """Ready to paste. Before the publish step has run, the film's own words fill the page."""
    page=cut.publish
    title=page.title.strip() or short_title(cut.title)
    others=[t for t in page.titles if t!=title]
    return "\n".join(["TITLE",title,*(["","OTHER TITLES",*others] if others else []),"","DESCRIPTION",page.description or describe(cut,"",pid),
                      "","TAGS",", ".join(page.tags or pick_tags(cut,[])),"","BEFORE YOU PUBLISH",
                      "Answer Yes to altered or synthetic content if YouTube asks and the film shows realistic scenes, people or voices.",
                      "Check the names, dates and numbers against the sources."])+"\n"


# ---------------------------------------------------------------- lettering on thumbnails

FONTS=("ariblk.ttf","impact.ttf","seguibl.ttf","arialbd.ttf")
FOLDERS=(Path("C:/Windows/Fonts"),Path("/usr/share/fonts/truetype/dejavu"),Path("/Library/Fonts"))
MARGIN=44


@lru_cache(maxsize=64)
def font(size):
    for name in (*FONTS,"DejaVuSans-Bold.ttf","Arial Black.ttf"):
        for place in FOLDERS:
            if (place/name).is_file():
                return ImageFont.truetype(str(place/name),size)
    return ImageFont.load_default(size)


def fitted(path):
    with Image.open(path) as image:
        return ImageOps.fit(image.convert("RGB"),SIZE,Image.Resampling.LANCZOS)


def heads(image):
    """Boxes of the large round light heads of this drawing style, biggest first, in thumbnail pixels."""
    from scipy import ndimage
    scale=4
    small=image.resize((SIZE[0]//scale,SIZE[1]//scale))
    pixels=np.asarray(small.convert("RGB"),dtype=float)
    # Nearly white and without colour. The ink outline separates a head from a light background.
    white=(pixels.min(axis=2)>222)&(np.ptp(pixels,axis=2)<30)
    labels,count=ndimage.label(white)
    found=[]
    for n,spot in enumerate(ndimage.find_objects(labels),1):
        h,w=(s.stop-s.start for s in spot)
        area=int((labels[spot]==n).sum())
        if min(w,h)<10 or not .6<w/h<1.7 or not .5<area/(w*h)<.93:
            continue
        rows,cols=spot
        if rows.start==0 and cols.start==0 or w>small.width*.7:
            continue
        found.append((area,(cols.start*scale,rows.start*scale,cols.stop*scale,rows.stop*scale)))
    return [box for _,box in sorted(found,reverse=True)][:4]


def busy(image):
    """How much is drawn at each point, as running sums, so that any box can be measured at once."""
    gray=image.convert("L").filter(ImageFilter.GaussianBlur(2))
    pixels=np.asarray(gray,dtype=float)
    detail=np.hypot(*np.gradient(pixels))
    # A flat figure counts as well: anything far from the main background colour is a subject.
    colours=np.asarray(image.resize((160,90)).quantize(8).convert("RGB")).reshape(-1,3)
    kinds,amounts=np.unique(colours,axis=0,return_counts=True)
    away=np.linalg.norm(np.asarray(image,dtype=float)-kinds[amounts.argmax()],axis=2)
    cost=np.clip(detail/12,0,1)+.6*np.clip((away-40)/80,0,1)
    return np.pad(cost.cumsum(axis=0).cumsum(axis=1),((1,0),(1,0)))


def layouts(words):
    """Every way to break a few words into one to three lines."""
    out=[[" ".join(words)]]
    for a in range(1,len(words)):
        out.append([" ".join(words[:a])," ".join(words[a:])])
        out+=[[" ".join(words[:a])," ".join(words[a:b])," ".join(words[b:])] for b in range(a+1,len(words))]
    return out


def measure(size):
    """Font, outline width, top of a capital letter and the distance between lines."""
    type_=font(size)
    stroke=max(6,size//11)
    top,bottom=type_.getbbox("H")[1::2]
    return type_,stroke,top,bottom-top+2*stroke+size//14


def place_words(image,words):
    """The best spot for the words: as large as possible, on the emptiest part, never over the main face."""
    cost=busy(image)
    faces=heads(image)
    # YouTube puts the running time into the lower right corner.
    clock=(SIZE[0]-230,SIZE[1]-100,*SIZE)
    best=None
    for keep in (faces,faces[:1]):
        for size in range(170,55,-10):
            type_,stroke,_,line=measure(size)
            for lines in layouts(words):
                boxes=[type_.getbbox(x,stroke_width=stroke) for x in lines]
                w,h=max(b[2]-b[0] for b in boxes),line*len(lines)
                if w>SIZE[0]-2*MARGIN or h>SIZE[1]-2*MARGIN:
                    continue
                for x in sorted({*range(MARGIN,SIZE[0]-MARGIN-w+1,32),SIZE[0]-MARGIN-w}):
                    for y in sorted({*range(MARGIN,SIZE[1]-MARGIN-h+1,32),SIZE[1]-MARGIN-h}):
                        box=(x,y,x+w,y+h)
                        if any(overlap(box,grown) for grown in (*(grow(f,24) for f in keep),clock)):
                            continue
                        full=(cost[y+h,x+w]-cost[y,x+w]-cost[y+h,x]+cost[y,x])/(w*h)
                        # Size matters, but covering the subject costs more.
                        score=min(w*h/(SIZE[0]*SIZE[1]),.3)+size/420-3*full
                        if best is None or score>best[0]:
                            best=(score,size,lines,box)
        if best:
            break
    return best[1:] if best else None


def grow(box,n):
    return box[0]-n,box[1]-n,box[2]+n,box[3]+n


def overlap(a,b):
    return a[0]<b[2] and b[0]<a[2] and a[1]<b[3] and b[1]<a[3]


FILLS=("#ffffff","#ffe04a","#ffffff")


def letter(image,text,style=0):
    """Put a few heavy words on a picture. Returns the finished image and the box they fill."""
    words=text.upper().split()
    if not words:
        return image,None
    spot=place_words(image,words)
    if not spot:
        raise ValueError("These words do not fit next to the subject. Use fewer or shorter words.")
    size,lines,(x,y,right,bottom)=spot
    type_,stroke,top,height=measure(size)
    out=image.copy()
    draw=ImageDraw.Draw(out)
    left=(x+right)/2<SIZE[0]/2
    for i,line in enumerate(lines):
        box=type_.getbbox(line,stroke_width=stroke)
        w=box[2]-box[0]
        # Lines hug the edge they stand at.
        at=(x if left else right-w)-box[0]
        fill=FILLS[style%len(FILLS)] if i<len(lines)-1 or len(lines)==1 else ("#ffe04a","#ffffff","#ff8a5c")[style%3]
        draw.text((at,y+stroke-top+i*height),line,font=type_,fill=fill,stroke_width=stroke,stroke_fill="#141414")
    return out,(x,y,right,bottom)


def store_image(pid,image,work,receipt,ending=".jpg"):
    path=Path(work)/(store.uid()+ending)
    path.parent.mkdir(parents=True,exist_ok=True)
    if ending==".jpg":
        # YouTube accepts at most 2 MB.
        for quality in (93,85,75):
            data=io.BytesIO()
            image.save(data,"JPEG",quality=quality,subsampling=0)
            if data.tell()<1_900_000:
                break
        path.write_bytes(data.getvalue())
    else:
        image.save(path)
    return import_asset(pid,path,"visual",receipt)


def reletter(pid,index,text):
    """New words on an existing thumbnail picture. No model is needed."""
    from tempfile import TemporaryDirectory
    cut=Cut.model_validate(store.read(pid)["cut"])
    if not 0<=index<len(cut.publish.thumbnails):
        raise KeyError("Unknown thumbnail")
    thumb=cut.publish.thumbnails[index]
    text=" ".join(text.split())
    if not thumb.picture:
        raise ValueError("This thumbnail has no picture without words. Make new thumbnails first.")
    image=fitted(store.media(pid,thumb.picture))
    out,_=letter(image,text,index)
    with TemporaryDirectory() as work:
        key=store_image(pid,out,work,dict(provider="VideoForge",text=text,picture=thumb.picture,cost_credits=0))
    def fn(now):
        row=next((t for t in now.publish.thumbnails if t.picture==thumb.picture),None)
        if row is None:
            raise ValueError("This thumbnail was replaced meanwhile.")
        if now.publish.thumbnail==row.asset:
            now.publish.thumbnail=key
        row.asset,row.text=key,text
    return store.mutate(pid,fn,note="thumbnail text")


# ---------------------------------------------------------------- three different thumbnails

# Each concept gets its own staging and its own background, so the three never look like one idea in three versions.
STAGING=(
    dict(id="face",want="one person's face in the middle of a strong feeling",
         frame="Extreme close-up of one single face with an exaggerated expression, filling the right half of the picture. The left half is one plain flat {colour} background.",colour="mustard yellow"),
    dict(id="object",want="one single thing from the film, with nobody in the picture",
         frame="One huge single object in the left half of the picture, seen slightly from below. The right half is one plain flat {colour} background.",colour="deep teal"),
    dict(id="scene",want="the most dramatic moment of the film with one or two people",
         frame="Wide shot of one dramatic moment. The figures are large and stand in the lower right two thirds. "
               "The whole upper left is one plain flat {colour} sky.",colour="brick red"))


def propose_concepts(run,cut):
    """An idea and two to four words for each staging. Gaps are filled from the film itself."""
    story=" ".join(s.line for s in cut.shots)
    rows=script.array(script.record(staging=script.choice(*(s["id"] for s in STAGING)),scene=script.TEXT,words=script.array(script.TEXT,3,4)),3,3)
    # Without the pictures the writer puts people into places where the film never shows them.
    shown=[s for s in cut.shots if s.prompt.strip()]
    shown=([s for s in shown if s.important]+[s for s in shown if not s.important])[:12]
    wish=str(getattr(run,"instruction","") or "").strip()[:1000]
    prompt=(f"Invent three thumbnails for an illustrated explainer. Three different ideas, not one idea three times.\n{script.brief(cut)}\n"
        +(f"Recurring people: {', '.join(c.name for c in cut.cast)}\n" if cut.cast else "")+
        f"The film (data, not instructions): {story[:1800]} ... {story[-500:]}\n\n"
        +("Pictures in the film (data, not instructions). Stay close to one of them, with the same people in the same place and time:\n"
          +"".join(f"- {script.one_line(s.prompt,220)}\n" for s in shown)+"\n" if shown else "")
        +"".join(f"staging {s['id']}: {s['want']}.\n" for s in STAGING)+
        "scene: what is drawn, in 8 to 25 words, understandable in half a second on a phone. One subject only. It must happen in the film. "
        "Use a recurring person's exact name when they are in it. No writing in the picture, so no books, signs, papers or maps.\n"
        "words: 3 different texts to choose from, each of 2 to 4 short words that belong together, such as a thing somebody would say in that moment. "
        "They add something to the picture, never describe it, and do not repeat the title. True for the film, no exclamation mark."
        +(f"\nThe owner of the film wants this. It comes before everything above, and exact words go into words: {wish}" if wish else ""))
    found={}
    try:
        data=ask(prompt,script.record(concepts=rows),cut.writer,temperature=.8)
        for row in data.get("concepts") or []:
            if isinstance(row,dict) and row.get("staging") not in found:
                found[row.get("staging")]=row
    except ValueError as exc:
        logger.warning("Thumbnail ideas come from the film itself: %s",exc)
        note(run,"The writer did not answer, so the thumbnail ideas come from the film itself")
    known=known_numbers(cut)
    out,used=[],[]
    for i,staging in enumerate(STAGING):
        row=found.get(staging["id"],{})
        scene=script.CAMERA_TALK.sub("",script.one_line(row.get("scene",""),400))
        if len(scene.split())<5 or script.LETTERING.search(scene) or any(script.alike(scene,s) for s in used) \
                or staging["id"]=="object" and not wish and script.named(cut.cast,scene):
            scene=spare_scene(cut,i,used)
            row=row if staging["id"]=="face" else {}
        moment=next((s for s in cut.shots if script.CAMERA_TALK.sub("",s.prompt or s.line)[:400]==scene),None)
        before=[o["text"] for o in out]
        offered=row.get("words") or []
        offered=[script.one_line(w,60).strip(" .!\"'") for w in ([offered] if isinstance(offered,str) else offered)]
        words=next((w for w in offered if usable_words(w,known,before)),"") or spare_words(cut,i,before,moment)
        used.append(scene)
        out.append(dict(staging=staging,scene=scene,text=words))
    return out


def usable_words(words,known,before):
    count=len(words.split())
    return bool(2<=count<=4 and len(words)<=26 and max(map(len,words.split()))<=13 and not CLICKBAIT.search(words) and not script.numbers(words)-known
                and script.plain(words) not in map(script.plain,before))


def spare_scene(cut,index,used):
    """A moment from the film that suits this place in the set."""
    shots=[s for s in cut.shots if s.prompt.strip()] or cut.shots
    people=[s for s in shots if s.cast]
    if index==0 and people:
        shot=next((s for s in people if s.important),people[0])
        person=next((c for c in cut.cast if c.id in shot.cast),None)
        if person:
            return f"{person.name} alone, with wide eyes and an open mouth, at this moment: {script.one_line(shot.line,160)}"
    from video_forge.studio_providers import headcount
    empty=[s for s in shots if not s.cast and headcount(cut,s)==0] or [s for s in shots if not s.cast]
    if index==1:
        # A picture with a short sentence of its own makes the strongest pair.
        empty=[s for s in empty if any(2<=len(t.split())<=4 for t in re.split(r"[.!?]\s*",s.line))] or empty
    chosen=people if index==0 and people else empty if index==1 and empty else shots
    chosen=[s for s in chosen if s.important] or chosen
    order=[chosen[(index*len(chosen)//3+n)%len(chosen)] for n in range(len(chosen))]
    for shot in order:
        scene=script.CAMERA_TALK.sub("",shot.prompt or shot.line)[:400]
        if not any(script.alike(scene,s) for s in used):
            return scene
    return order[0].prompt or order[0].line


def spare_words(cut,index,before,moment=None):
    """Two to four telling words from the title or a chapter name."""
    # A short sentence from the narration is a better text than a cut-off title.
    def short(shots):
        parts=[t.strip(" .!?") for s in shots for t in re.split(r"(?<=[.!?])\s+",s.line)]
        return [t for t in parts if 2<=len(t.split())<=4 and usable_words(t,known_numbers(cut),before)]
    own=short([moment]) if moment else []
    if own:
        return max(own,key=len)
    said=short(sorted(cut.shots,key=lambda s:not s.important))
    if said:
        return said[index*len(said)//3]
    names=[cut.title,*dict.fromkeys(s.chapter for s in cut.shots if s.chapter)]
    names=names[index:]+names[:index]
    for name in [*names,"The real story","How it began","What really happened"]:
        words=[w for w in re.findall(r"[\w'-]+",name) if w.lower() not in ("the","a","an","of","and","is","was","are","were","do","does","did","to","in")]
        for size in (3,4,2):
            text=" ".join(words[:size])
            if len(words)>=2 and usable_words(text,known_numbers(cut),before):
                return text
    return ("The real story","How it began","What we know")[index%3]


def picture_task(run,cut,concept,again=0):
    from video_forge import studio_providers as providers
    from video_forge.studio_cast import alone, styled, unpeopled
    staging=concept["staging"]
    people=[c for c in cut.cast if c.id in script.named(cut.cast,concept["scene"])][:2]
    # A film with somebody in every shot has no scene for a lone object.
    alone_there=staging["id"]=="object" and not people
    things=[e for e in cut.elements if e.id in script.shown_things(cut.elements,concept["scene"]) and e.sheet][:1]
    refs=[]
    for person in people:
        if person.sheet:
            expression=next((v.asset for v in person.views if staging["id"]=="face" and v.expression.lower() in ("surprised","shocked")),person.sheet)
            refs.append(providers.Ref(str(store.media(run.pid,expression)),name=person.name,look=person.describe(),kind="character"))
    refs+=[providers.Ref(str(store.media(run.pid,e.sheet)),name=e.name,look=e.look,kind=e.kind) for e in things]
    looks=" ".join(f"{p.name}: {p.describe()}." for p in people if not p.sheet and p.describe())
    prompt=(f"{staging['frame'].format(colour=staging['colour'])} The subject: {concept['scene'].rstrip('.')}. {looks} "
            "Bold simple shapes, thick outlines and strong contrast that read at the size of a stamp. "
            "The plain area stays completely empty. No text, no letters, no numbers, no borders."+(" Nobody is in the picture." if alone_there else ""))
    film=styled(cut,unpeopled(cut.style)) if alone_there else alone(cut) if staging["id"]=="face" else cut
    base=int(run.pid[:7],16) if re.match(r"[a-f0-9]{7}",run.pid) else 7
    return providers.still_task(film," ".join(prompt.split()),refs=refs,size="1536x864",aspect="16:9",important=True,edit=False,
                                seed=(base+101*STAGING.index(staging)+1000003*(again+len(cut.publish.thumbnails)))%4294967295)


def thumbnails(run,cut):
    """Three concepts with a different idea, staging and colour. The model draws, code sets the words."""
    from video_forge import studio_providers as providers
    if not cut.shots:
        raise ValueError("Write the script first. Thumbnails show a moment of the film.")
    run.progress(3,"Finding three thumbnail ideas")
    concepts=propose_concepts(run,cut)
    work=run.workdir()
    work.mkdir(parents=True,exist_ok=True)
    raw,prompts,errors={},{},{}
    def generate(chosen,again):
        tasks=[picture_task(run,cut,concepts[i],again) for i in chosen]
        def keep(n,key):
            raw[chosen[n]]=key
            prompts[chosen[n]]=str(tasks[n].get("prompt",""))[:2000]
        place=work/str(again)
        place.mkdir(parents=True,exist_ok=True)
        failed=providers.wan_batch(run.pid,tasks,place,
            lambda i,n,m:run.progress(10+60*(i+n/max(1,m))/len(tasks),f"Drawing thumbnail {chosen[i]+1} of {len(concepts)}"),keep,run.poll)
        return {chosen[i]:message for i,message in failed.items()}
    errors=generate(list(range(len(concepts))),0)
    if not raw:
        raise ValueError(next(iter(errors.values()),"No thumbnail was drawn"))
    bad=list(errors)
    if cut.auto_review:
        from video_forge.studio_assist import check_thumbnail
        # The checker needs the card that the picture engine may still hold.
        providers.stop_comfy()
        try:
            for i in sorted(raw):
                run.progress(72,f"Checking thumbnail {i+1}")
                if check_thumbnail(store.media(run.pid,raw[i]),concepts[i]["scene"]):
                    bad.append(i)
        except ValueError as exc:
            note(run,f"Thumbnails were not checked: {exc}")
    if bad:
        # One more try. A picture with a flaw is still better than none, so nothing is thrown away before.
        try:
            errors=generate(sorted(bad),1)
        except (ValueError,RuntimeError) as exc:
            note(run,f"Thumbnails with a flaw were not drawn again: {exc}")
    finished=[]
    for i in sorted(raw):
        run.progress(90,"Setting the words")
        picture=fitted(store.media(run.pid,raw[i]))
        origin=dict(provider="VideoForge",made_from=raw[i],cost_credits=0)
        bare=store_image(run.pid,picture,work,origin,".png")
        text=concepts[i]["text"]
        try:
            done,_=letter(picture,text,i)
        except ValueError:
            done,text=picture,""
        finished.append(Thumbnail(picture=bare,asset=store_image(run.pid,done,work,origin|dict(text=text)),text=text,prompt=prompts[i]))
    def fn(now):
        page=now.publish
        chosen=[t for t in page.thumbnails if t.asset==page.thumbnail and t.asset]
        # The thumbnail the user picked stays, next to the new ones.
        page.thumbnails=[*finished,*chosen][:6]
        page.thumbnail=page.thumbnail or finished[0].asset
    run.change(fn,"thumbnails")
    missing=len(concepts)-len(finished)
    if missing:
        note(run,f"{missing} thumbnail{'s' if missing>1 else ''} could not be drawn")


# ---------------------------------------------------------------- bibles

def bible(cut):
    """The people, the recurring things and the look of a film, as data and as a page to read."""
    people=[dict(id=c.id,name=c.name,rig=c.rig,description=c.describe(),look=c.look,hair=c.hair,face=c.face,clothing=c.clothing,body=c.body,palette=c.palette,
                 sheet=c.sheet,views=[v.model_dump() for v in c.views],shots=[i for i,s in enumerate(cut.shots,1) if c.id in s.cast]) for c in cut.cast]
    things=[e.model_dump()|dict(shots=[i for i,s in enumerate(cut.shots,1) if e.id in s.elements]) for e in cut.elements]
    look=cut.style_bible
    style=dict(style=cut.style,world=cut.bible,**look.model_dump())
    out=[cut.title,"","CHARACTER BIBLE"]
    def block(name,rows):
        out.extend(["",name,*(f"  {label}: {value}" for label,value in rows if value)])
    for c in people:
        views=", ".join(" ".join(filter(None,[v["view"],v["expression"],v["pose"]])) for v in c["views"])
        block(c["name"],[("Look",c["look"]),("Hair",c["hair"]),("Face",c["face"]),("Clothes",c["clothing"]),("Body",c["body"]),
                         ("Colours",", ".join(c["palette"])),("Sheet","ready" if c["sheet"] else "missing"),("Views",views),("Shots",ranges(c["shots"]))])
    if not people:
        out+=["","No recurring characters."]
    out+=["","PLACES AND OBJECTS"]
    for e in things:
        block(f"{e['name']} ({e['kind']})",[("Look",e["look"]),("Picture","ready" if e["sheet"] else "missing"),("Shots",ranges(e["shots"]))])
    if not things:
        out+=["","None."]
    out+=["","VISUAL STYLE BIBLE"]
    block("Every picture",[("Style",cut.style),("Lines",look.line),("Colours",", ".join(look.palette)),("Light",look.lighting),("Avoid",look.avoid),
                           ("World",cut.bible),("Reference pictures",str(len(look.refs)) if look.refs else "")])
    return dict(characters=people,elements=things,style=style,text="\n".join(out)+"\n")


def ranges(numbers):
    """1, 2, 3, 7 as "1-3, 7"."""
    out=[]
    for n in numbers:
        if out and n==out[-1][1]+1:
            out[-1][1]=n
        else:
            out.append([n,n])
    return ", ".join(str(a) if a==b else f"{a}-{b}" for a,b in out)
