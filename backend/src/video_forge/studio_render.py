"""Frame-aligned preview and deliverable exports for the same non-destructive cut."""
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
import wave
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from video_forge.studio_store import Cut, ROOT, media, uid

VERSION="v8"
RATE=48000
MOVING=(".mp4",".mov",".webm")
FADE=9
FONT=Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts/segoeuib.ttf"
FFMPEG=("ffmpeg","-v","error","-nostdin","-y")
# Every picture ends up as limited range BT.709, otherwise JPEG shots differ from PNG and video shots.
TV="out_range=tv:out_color_matrix=bt709"
TAGS=("-color_range","tv","-colorspace","bt709","-color_primaries","bt709","-color_trc","bt709")
making={}


def run(*args,timeout=900,poll=None,cwd=None,log=False):
    """Run a media tool. poll() may raise to stop it early. log=True returns stderr."""
    proc=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,cwd=cwd,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    limit=time.monotonic()+timeout
    try:
        while True:
            try:
                out,err=proc.communicate(timeout=.3 if poll else timeout)
                break
            except subprocess.TimeoutExpired:
                if poll:
                    poll()
                if time.monotonic()>=limit:
                    raise ValueError("Media processing took too long")
    except BaseException:
        proc.kill()
        proc.communicate()
        raise
    if proc.returncode:
        raise ValueError(err.decode("utf8","replace")[-480:] or "Media processing failed")
    return err if log else out


def probe(path):
    return json.loads(run("ffprobe","-v","error","-show_entries",
         "format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate,duration,sample_rate,nb_frames",
         "-of","json",str(path),timeout=30))


def import_asset(pid,path,kind,receipt=None):
    from video_forge.studio_store import MEDIA
    path=Path(path)
    ext=path.suffix.lower()
    if ext not in ((".jpg",".jpeg",".png",".webp",".mp4",".webm",".mov") if kind=="visual" else (".wav",".mp3",".m4a")):
        raise ValueError("Unsupported media type")
    info=probe(path)
    stream="video" if kind=="visual" else "audio"
    # A broken picture still reports a stream, but without a size.
    if not any(s["codec_type"]==stream and (kind!="visual" or s.get("width")) for s in info["streams"]):
        raise ValueError("Wrong media stream")
    dest=MEDIA/pid/(uid()+ext)
    dest.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(path,dest)
    dest.with_suffix(".json").write_text(json.dumps({"probe":info,"source":receipt or {"provider":"import"}},indent=2),encoding="utf8")
    return dest.name


def receipt(pid,key):
    return json.loads(media(pid,key).with_suffix(".json").read_text(encoding="utf8"))


def length(info,kind):
    """Seconds and frame rate of the picture or sound in a probe."""
    stream=next((s for s in info["streams"] if s["codec_type"]==kind),{})
    top,_,bottom=stream.get("avg_frame_rate","0/0").partition("/")
    rate=float(top)/float(bottom) if float(bottom or 0) and float(top) else 24
    return float(stream.get("duration") or info["format"].get("duration") or 0),rate


def qc(pid,cut,shots=None):
    warnings=[]
    first,last=shots or (1,len(cut.shots))
    seen=Counter(s.visual for s in cut.shots if s.visual)
    for i,s in enumerate(cut.shots,1):
        if not first<=i<=last:
            continue
        for kind in ("audio","visual"):
            key=getattr(s,kind)
            if not key:
                warnings.append(f"Shot {i} needs {kind}")
                continue
            if kind=="visual" and not key.endswith(MOVING):
                continue
            seconds,_=length(receipt(pid,key)["probe"],"audio" if kind=="audio" else "video")
            if kind=="audio" and not s.audio_trimmed and seconds>s.audio_offset+s.duration+.06:
                warnings.append(f"Shot {i} cuts off narration")
            if kind=="visual" and s.offset+s.duration>seconds+.1:
                warnings.append(f"Shot {i} holds its final frame")
        if seen[s.visual]>1:
            warnings.append(f"Shot {i} reuses a visual")
    return warnings


def stamp(seconds,mark=","):
    s,ms=divmod(round(seconds*1000),1000)
    m,s=divmod(s,60)
    h,m=divmod(m,60)
    return f"{h:02}:{m:02}:{s:02}{mark}{ms:03}"


def plain(word):
    return re.sub(r"\W","",word).lower()


def timed_words(pid,shot,span):
    """Caption words with start and end inside the shot. Real narration timing when it matches the text."""
    text=(shot.caption or shot.line).split()
    source=receipt(pid,shot.audio)
    spoken=source["source"].get("words") or []
    names,wanted=[plain(w[0]) for w in spoken],[plain(w) for w in text]
    # A split shot keeps the whole recording, so its words are a run somewhere inside. One half may have none.
    part=not shot.caption and (shot.audio_offset>0 or shot.audio_trimmed)
    runs=[i for i in range(len(names)-max(1,len(wanted))+1) if names[i:i+len(wanted)]==wanted] if wanted or part else []
    if runs:
        i=min(runs,key=lambda i:abs(spoken[i][1]-shot.audio_offset))
        heard=[(w,a-shot.audio_offset,b-shot.audio_offset) for w,a,b in spoken]
        if part:
            # Splitting may put a word in the wrong half's line. Each word belongs where most of it is heard.
            return [(text[k-i] if i<=k<i+len(text) else w,max(0,a),min(span,b)) for k,(w,a,b) in enumerate(heard)
                    if 0<=(a+b)/2<shot.duration and a<span]
        words=[(w,a,b) for w,(_,a,b) in zip(text,heard[i:])]
        words=[(w,max(0,a),min(span,b)) for w,a,b in words if a<span-.04 and b>0]
        if words:
            return words
    seconds=length(source["probe"],"audio")[0]-shot.audio_offset
    seconds=max(.1,min(span,seconds if seconds>0 else span,max(.1,shot.duration-shot.pause)))
    weights=[len(w)+(4 if w[-1] in ".?!,;:" else 1) for w in text]
    out,t=[],0
    for word,weight in zip(text,weights):
        out.append((word,t,t:=t+seconds*weight/sum(weights)))
    return out


def phrases(words,limit,size=len):
    """Split timed words into balanced phrases, preferring to break at punctuation."""
    space=size(" ")
    sentence,out=[],[]
    for n,word in enumerate(words,1):
        sentence.append(word)
        if n<len(words) and (len(sentence)<3 or not re.search(r"[.?!…][\"'”’)]*$",word[0])):
            continue
        ends=[0]
        for w in sentence:
            ends.append(ends[-1]+size(w[0])+space)
        target=ends[-1]/math.ceil(ends[-1]/limit)
        best=[(0,0)]
        for i in range(1,len(ends)):
            choices=[]
            for j in range(i-1,-1,-1):
                width=ends[i]-ends[j]
                if width-space>limit and j<i-1:
                    break
                stop=0 if i==len(sentence) or sentence[i-1][0][-1] in ",;:—–" else .1
                choices.append((best[j][0]+(width/target-1)**2+stop,j))
            best.append(min(choices))
        cuts=[len(sentence)]
        while cuts[-1]:
            cuts.append(best[cuts[-1]][1])
        cuts.reverse()
        out+=[sentence[a:b] for a,b in zip(cuts,cuts[1:])]
        sentence=[]
    return out


def wrap(words,limit,size=len):
    """One line, or two of similar width."""
    texts=[w[0] for w in words]
    if len(texts)<2 or size(" ".join(texts))<=limit:
        return [words]
    i=min(range(1,len(texts)),key=lambda i:max(size(" ".join(texts[:i])),size(" ".join(texts[i:]))))
    return [words[:i],words[i:]]


def cues(groups,span):
    """Phrases stay up until the next one begins, or shortly after the last word."""
    starts=[g[0][1] for g in groups]+[span]
    return [(a,min(b,g[-1][2]+.5),g) for a,b,g in zip(starts,starts[1:],groups) if min(b,g[-1][2]+.5)>a]


def subtitles(words,mode,w,h,span,path):
    """Write burned-in captions as ASS. They keep clear of the edges and of the controls on vertical video."""
    from PIL import ImageFont
    tall=h>w
    size=round((w*.064 if tall else h*.052)*(1.3 if mode=="words" else 1))
    try:
        font=ImageFont.truetype(str(FONT),size)
        name="Segoe UI"
    except OSError:
        font=ImageFont.load_default(size=size)
        name="Arial"
    room=w*(.84 if tall else .66)
    def moment(t):
        s,cs=divmod(round(t*100),100)
        return f"{s//3600}:{s//60%60:02}:{s%60:02}.{cs:02}"
    def clean(word):
        return word.replace("\\","/").replace("{","(").replace("}",")")
    rows=[]
    groups=phrases(words,room if mode=="words" else room*1.7,font.getlength)
    for start,end,group in cues(groups,span):
        lines=wrap(group,room,font.getlength)
        widest=max(font.getlength(" ".join(x[0] for x in line)) for line in lines)
        # libass sizes fonts by line height, Pillow by em.
        scale=min(1,room/widest)*sum(font.getmetrics())
        def show(a,b,current=None):
            text="\\N".join(" ".join(r"{\c&H3DC8FF&}"+clean(x[0])+r"{\c&HE4F8FF&}" if x is current else clean(x[0])
                                      for x in line) for line in lines)
            if moment(b)>moment(a):
                rows.append(f"Dialogue: 0,{moment(a)},{moment(b)},Main,,0,0,0,,{{\\fs{scale:.1f}}}{text}")
        if mode=="line":
            show(start,end)
            continue
        for i,word in enumerate(group):
            show(start if not i else word[1],group[i+1][1] if i+1<len(group) else end,word)
    path.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,OutlineColour,BackColour,Bold,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Main,{name},{size},&H00E4F8FF,&H001F191C,&H801F191C,-1,1,{size*.13:.1f},{size*.04:.1f},2,{round(w*.05)},{round(w*.05)},{round(h*(.2 if tall else .07))},1

[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""+"\n".join(rows)+"\n",encoding="utf8")


def title_image(layer,path):
    import textwrap
    from PIL import Image,ImageDraw,ImageFont
    try:
        font=ImageFont.truetype("arialbd.ttf",72)
    except OSError:
        font=ImageFont.load_default(size=72)
    text="\n".join(textwrap.wrap(layer.text,width=28))
    image=Image.new("RGBA",(1,1))
    l,t,r,b=ImageDraw.Draw(image).multiline_textbbox((0,0),text,font=font,align="center")
    image=Image.new("RGBA",(r-l+100,b-t+70))
    draw=ImageDraw.Draw(image)
    draw.rounded_rectangle((0,0,image.width-1,image.height-1),radius=28,fill=(28,25,31,235))
    draw.multiline_text((50-l,35-t),text,font=font,fill="#fff8e4",align="center")
    image.save(path)


def picture(pid,shot,target,w,h,fps,n):
    """Inputs, filter graph and temporary files that draw one shot. The graph ends in [picture]."""
    visual=media(pid,shot.visual)
    video=visual.suffix in MOVING
    info=receipt(pid,shot.visual)["probe"]
    args=[]
    if video:
        # A seek past the last frame yields nothing to hold.
        seconds,rate=length(info,"video")
        args+=["-ss",f"{max(0,min(shot.offset,seconds-1.5/rate)) if seconds else shot.offset:.6f}"]
    extra=[]
    if visual.suffix in (".png",".webp"):
        from PIL import Image
        from video_forge.studio_stage import flat
        with Image.open(visual) as image:
            if image.has_transparency_data:
                visual=target.with_suffix(".flat.png")
                flat(image).save(visual,compress_level=1)
                extra.append(visual)
    args+=["-i",str(visual)]
    span=n/fps
    zooming=shot.motion in ("push","pull","pan","keyframes") or shot.zoom!=1
    # A picture with spare detail moves on a larger canvas, so zooming in stays sharp.
    wide=next((x.get("width",0) for x in info["streams"] if x["codec_type"]=="video"),0)
    k=2 if zooming and wide>1.4*w else 1
    base=(f"scale={w*k}:{h*k}:force_original_aspect_ratio=increase:force_divisible_by=2:{TV},"
          f"crop={w*k}:{h*k},setsar=1,format=yuv420p")
    if not video:
        base+=f",loop=loop={n}:size=1:start=0,settb=1/{fps},setpts=N"
    if zooming:
        t=f"min(1,(on-1)/{max(n-1,1)})"
        ease=f"({t})*({t})*(3-2*({t}))"
        zoom,x,y=f"{shot.zoom}",f"{shot.x}",f"{shot.y}"
        if shot.motion=="keyframes":
            zoom+=f"+({shot.end_zoom}-{shot.zoom})*{ease}"
            x+=f"+({shot.end_x}-{shot.x})*{ease}"
            y+=f"+({shot.end_y}-{shot.y})*{ease}"
        if shot.motion=="push":
            zoom+=f"+0.12*{ease}"
        if shot.motion=="pull":
            zoom+=f"+0.12*(1-{ease})"
        if shot.motion=="pan":
            zoom+="+0.15"
            x=ease
        # perspective samples between pixels. zoompan jumps by whole ones, which shows as jitter in slow moves.
        left,top=f"(W-W/({zoom}))*({x})",f"(H-H/({zoom}))*({y})"
        right,bottom=f"{left}+W/({zoom})",f"{top}+H/({zoom})"
        base+=(f",fps={fps}" if video else "")+(f",perspective=x0='{left}':y0='{top}':x1='{right}':y1='{top}':"
               f"x2='{left}':y2='{bottom}':x3='{right}':y3='{bottom}':interpolation=cubic:eval=frame")
        base+=f",scale={w}:{h}" if k>1 else ""
    base+=f",fps={fps},tpad=stop_mode=clone:stop_duration={span},trim=end_frame={n},setpts=PTS-STARTPTS"
    if shot.motion=="fade":
        base+=f",fade=in:0:{min(n//2,8)},fade=out:{max(0,n-8)}:8"
    graph=[f"[0:v]{base}[base]"]
    last="base"
    for i,layer in enumerate(shot.layers):
        if layer.asset:
            source=media(pid,layer.asset)
        else:
            source=target.with_suffix(f".{i}.png")
            title_image(layer,source)
            extra.append(source)
        args+=["-i",str(source)]
        start,finish=layer.start*span,layer.end*span
        pos=f"clip((t-{start})/({finish}-{start}),0,1)"
        x=f"main_w*({layer.x}+({layer.end_x}-{layer.x})*{pos})-overlay_w/2"
        y=f"main_h*({layer.y}+({layer.end_y}-{layer.y})*{pos})-overlay_h/2"
        angle=f"{layer.rotation}*PI/180"
        graph.append(f"[{i+1}:v]scale={max(2,round(w*layer.scale))}:-2,format=rgba,"
                     f"rotate={angle}:ow=rotw({angle}):oh=roth({angle}):c=none,colorchannelmixer=aa={layer.opacity},"
                     f"scale={TV},format=yuva420p,setpts=PTS-STARTPTS+{start}/TB[layer{i}]")
        graph.append(f"[{last}][layer{i}]overlay=x='{x}':y='{y}':enable='between(t,{start},{finish})'[over{i}]")
        last=f"over{i}"
    # Overlays longer than the shot would otherwise extend it.
    graph.append(f"[{last}]trim=end_frame={n},setpts=PTS-STARTPTS[picture]")
    return args,graph,extra


def last_frame(pid,shot,target,w,h,fps,n,poll=None):
    """The frame a crossfade starts from, stored without loss."""
    args,graph,extra=picture(pid,shot,target,w,h,fps,n)
    graph.append(f"[picture]trim=start_frame={n-1},setpts=PTS-STARTPTS[last]")
    try:
        run(*FFMPEG,*args,"-filter_complex",";".join(graph),"-map","[last]","-frames:v","1","-c:v","ffv1",*TAGS,str(target),poll=poll)
    finally:
        for path in extra:
            path.unlink(missing_ok=True)


def segment(pid,shot,target,w,h,fps,n,before=None,words=None,captions="off",preview=True,poll=None):
    """Encode exactly n silent frames of one shot."""
    args,graph,extra=picture(pid,shot,target,w,h,fps,n)
    last="picture"
    if before:
        args+=["-i",str(before)]
        k=max(1,min(FADE,n-1))
        graph.append(f"[{len(shot.layers)+1}:v]loop=loop={k}:size=1:start=0,settb=1/{fps},setpts=N,trim=end_frame={k}[before]")
        # blend counts N from 1 but n from 0.
        graph.append(f"[{last}][before]blend=all_expr='B+(A-B)*N/{k+1}+.5':enable='lt(n,{k})'[blend]")
        last="blend"
    if words and captions!="off":
        text=target.with_suffix(".ass")
        subtitles(words,captions,w,h,n/fps,text)
        extra.append(text)
        graph.append(f"[{last}]ass=f={text.name}:fontsdir=fonts[text]")
        last="text"
    graph.append(f"[{last}]format=yuv420p,setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709[out]")
    crf,preset=("21","veryfast") if preview else ("17" if min(w,h)<1440 else "18","fast" if min(w,h)<2160 else "veryfast")
    try:
        run(*FFMPEG,"-filter_complex_threads","4",*args,"-filter_complex",";".join(graph),"-map","[out]","-frames:v",str(n),
            "-c:v","libx264","-preset",preset,"-crf",crf,"-threads","4",*TAGS,str(target),
            poll=poll,cwd=target.parent)
    finally:
        for path in extra:
            path.unlink(missing_ok=True)
    made=int(probe(target)["streams"][0].get("nb_frames",0))
    if made!=n:
        target.unlink()
        raise ValueError(f"drew {made} of {n} frames")


def sound(pid,shot,target,fps,n,poll=None):
    """Narration and effect as PCM with exactly the length of n frames."""
    samples=n*RATE//fps
    args=["-ss",str(shot.audio_offset),"-i",str(media(pid,shot.audio))]
    tail=f"aresample={RATE},aformat=sample_fmts=fltp:channel_layouts=stereo"
    graph=f"[0:a]{tail},volume={shot.gain},apad,atrim=end_sample={samples}[voice]"
    last="voice"
    if shot.effect:
        args+=["-i",str(media(pid,shot.effect))]
        graph+=f";[1:a]{tail},volume={shot.effect_gain}[fx];[voice][fx]amix=inputs=2:duration=first:normalize=0[mix]"
        last="mix"
    run(*FFMPEG,*args,"-filter_complex",graph,"-map",f"[{last}]","-c:a","pcm_s16le",str(target),poll=poll)


def join(clips,target,fps):
    """Append PCM files. Sample counts are exact, so sound cannot drift however many shots there are."""
    with wave.open(str(target),"wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(RATE)
        for path,n in clips:
            with wave.open(str(path)) as clip:
                wanted=n*RATE//fps
                data=clip.readframes(wanted)
            # A seek beyond the end of a recording gives no samples at all.
            out.writeframesraw(data.ljust(wanted*4,b"\0"))


def token(*parts):
    return hashlib.sha256(json.dumps([VERSION,*parts],sort_keys=True).encode()).hexdigest()


def look(shot):
    return shot.model_dump(include={"visual","offset","motion","zoom","end_zoom","x","y","end_x","end_y","layers"})


def keep(path,make):
    """Create a cached file once. Interrupted work never leaves a partial entry."""
    # Shots that look the same share a file, and Windows cannot replace one that ffmpeg is reading.
    with making.setdefault(path,threading.Lock()):
        if not path.exists():
            temp=path.with_name(uid()+path.suffix)
            try:
                make(temp)
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
    return path


def master(pid,cut,out,seconds,poll):
    """Mix music under the narration, set the loudness in two passes and join the picture."""
    args=["-i",str(out/"narration.wav")]
    graph="[0:a]anull[mix]"
    if cut.music:
        args+=["-stream_loop","-1","-i",str(media(pid,cut.music))]
        tail=f"atrim=end={seconds:.6f},afade=t=out:st={max(0,seconds-2):.6f}:d={min(2,seconds):.6f}"
        bed=f"[1:a]aresample={RATE},aformat=sample_fmts=fltp:channel_layouts=stereo,volume={cut.music_gain}"
        if cut.duck:
            graph=(f"[0:a]asplit[voice][key];{bed}[bed];[bed][key]sidechaincompress=threshold=0.04:ratio=4:attack=20:release=500,"
                   f"{tail}[low];[voice][low]amix=inputs=2:duration=first:normalize=0[mix]")
        else:
            graph=f"{bed},{tail}[low];[0:a][low]amix=inputs=2:duration=first:normalize=0[mix]"
    norm="loudnorm=I=-15:TP=-2:LRA=11"
    report=run("ffmpeg","-v","info","-nostats","-nostdin",*args,"-filter_complex",graph+";[mix]ebur128=peak=true:framelog=quiet[a]",
               "-map","[a]","-f","null","-",timeout=3600,poll=poll,log=True).decode("utf8","replace").rpartition("Summary:")[2]
    level={a:float(re.search(rf"\b{b}:\s+(\S+)",report)[1]) for a,b in
           dict(measured_I="I",measured_thresh="Threshold",measured_LRA="LRA",measured_TP="Peak").items()}
    # Silence has nothing to measure.
    if level["measured_I"]>-69 and math.isfinite(level["measured_TP"]):
        norm+=":linear=true:"+":".join(f"{a}={b}" for a,b in level.items())
    film=out/"film.mp4"
    # Joining rounds each clip start to a microsecond. Put every frame back on the exact grid.
    grid=":".join(f"{k.lower()}=round({k}*TB*{cut.fps})/({cut.fps}*TB)" for k in ("PTS","DTS"))
    run(*FFMPEG,*args,"-f","concat","-safe","0","-i",str(out/"segments.txt"),
        "-filter_complex",graph+f";[mix]{norm},aresample={RATE}[a]","-map",f"{2 if cut.music else 1}:v","-map","[a]",
        "-c:v","copy","-bsf:v","setts="+grid,"-c:a","aac","-b:a","192k","-movflags","+faststart",str(film),timeout=3600,poll=poll)
    return film


def render(pid,revision,cut:Cut,preview,progress,shots=None):
    """Render the cut and return the export key. shots=(first,last) previews a range, counted from 1."""
    first,last=shots or (1,len(cut.shots))
    if shots and (not preview or not 1<=first<=last<=len(cut.shots)):
        raise ValueError("Choose a valid range of shots to preview")
    chosen=list(enumerate(cut.shots,1))[first-1:last]
    if not chosen or any(not s.visual or not s.audio for _,s in chosen):
        raise ValueError("Every shot needs a visual and narration")
    issues=qc(pid,cut,shots)
    if not preview and any("cuts off narration" in s for s in issues):
        raise ValueError("Resolve clipped narration before export")
    h=540 if preview else cut.height
    w=h*16//9
    if cut.aspect=="9:16":
        w,h=h,w
    fps=cut.fps
    cache=ROOT/"cache"/pid
    (cache/"fonts").mkdir(parents=True,exist_ok=True)
    if FONT.exists() and not (cache/"fonts"/FONT.name).exists():
        shutil.copyfile(FONT,cache/"fonts"/FONT.name)
    rows=[]
    t=0
    frames=0
    for number,s in chosen:
        t+=s.duration
        n=max(1,round(t*fps)-frames)
        rows.append(dict(number=number,shot=s,first=frames,frames=n,words=timed_words(pid,s,n/fps)))
        frames+=n
    halt=threading.Event()
    def poll():
        if halt.is_set():
            raise InterruptedError()
    def build(i):
        row=rows[i]
        s,n=row["shot"],row["frames"]
        try:
            poll()
            size=(w,h,fps,n)
            before=None
            mix=None
            if s.transition=="crossfade" and i:
                past=rows[i-1]
                mix=token("last",w,h,fps,past["frames"],look(past["shot"]))
                before=keep(cache/(mix+".nut"),lambda path:last_frame(pid,past["shot"],path,w,h,fps,past["frames"],poll))
            words=row["words"] if cut.captions!="off" else None
            clip=keep(cache/(token("picture",preview,size,look(s),mix,words and [cut.captions,words])+".mp4"),
                      lambda path:segment(pid,s,path,*size,before,words,cut.captions,preview,poll))
            voice=keep(cache/(token("sound",fps,n,s.audio,s.audio_offset,s.gain,s.effect,s.effect and s.effect_gain)+".wav"),
                       lambda path:sound(pid,s,path,fps,n,poll))
            return clip,voice
        except InterruptedError:
            raise
        except (ValueError,OSError) as exc:
            raise ValueError(f"Shot {row['number']} could not be rendered. {str(exc)[-200:]}") from exc
    progress(0,f"Rendering {len(rows)} shots")
    pool=ThreadPoolExecutor(max(2,min(6,(os.cpu_count() or 4)//5)))
    try:
        jobs=[pool.submit(build,i) for i in range(len(rows))]
        waiting=set(jobs)
        while waiting:
            done,waiting=wait(waiting,timeout=.5,return_when=FIRST_COMPLETED)
            for job in done:
                job.result()
            count=len(rows)-len(waiting)
            progress(int(94*count/len(rows)),f"Rendered {count} of {len(rows)} shots")
    except BaseException:
        halt.set()
        raise
    finally:
        pool.shutdown(wait=True,cancel_futures=True)
    clips=[job.result() for job in jobs]
    key=uid()
    out=ROOT/"outputs"/pid/key
    out.mkdir(parents=True)
    try:
        progress(95,"Mixing sound")
        (out/"segments.txt").write_text("\n".join("file '"+c.as_posix().replace("'","'\\''")+f"'\nduration {r['frames']/fps:.9f}"
                                                  for (c,_),r in zip(clips,rows)),encoding="utf8")
        join([(v,r["frames"]) for (_,v),r in zip(clips,rows)],out/"narration.wav",fps)
        film=master(pid,cut,out,frames/fps,lambda:progress(96,"Setting loudness and joining the film"))
        info=probe(film)
        stream=next((x for x in info["streams"] if x["codec_name"]=="h264"),{})
        if (stream.get("width"),stream.get("height"),int(stream.get("nb_frames",0)))!=(w,h,frames) \
                or abs(float(info["format"]["duration"])-frames/fps)>.12 \
                or not any(x["codec_name"]=="aac" for x in info["streams"]):
            raise ValueError("Export failed duration or codec verification")
        from video_forge.studio_package import write
        write(out,pid,revision,cut,rows,dict(info=info,issues=issues),preview)
    except BaseException:
        shutil.rmtree(out,ignore_errors=True)
        raise
    (out/"segments.txt").unlink()
    if preview:
        (out/"narration.wav").unlink()
    return key
