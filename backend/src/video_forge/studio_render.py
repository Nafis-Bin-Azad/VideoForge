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
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from video_forge.studio_store import Cut, ROOT, media, uid

VERSION="v9"
RATE=48000
MOVING=(".mp4",".mov",".webm")
FADE=9
# Frames each transition takes from the start of the new shot, so narration timing never changes.
JOINS={"crossfade":FADE,"black":11,"white":11,"wipe":12,"slide":12}
TAIL=.6         # seconds an effect may ring on into the next shot
DRIFT=.019      # widest sideways move of the nearest depth plane, as a share of the picture width
MOVE=.35        # seconds a layer takes to enter or leave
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


def import_asset(pid,path,kind,receipt=None,key=""):
    """Copy a file into the project with its receipt. key is only given for files that are the same everywhere."""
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
    dest=MEDIA/pid/(key or uid()+ext)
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
            if kind=="audio" and receipt(pid,key)["source"].get("match",1)<.8:
                warnings.append(f"Shot {i} may not say exactly what its line says. Listen to it once")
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
    # Centred lines have fractional edges, but a picture needs whole pixels.
    l,t,r,b=ImageDraw.Draw(image).multiline_textbbox((0,0),text,font=font,align="center")
    l,t,r,b=math.floor(l),math.floor(t),math.ceil(r),math.ceil(b)
    image=Image.new("RGBA",(r-l+100,b-t+70))
    draw=ImageDraw.Draw(image)
    draw.rounded_rectangle((0,0,image.width-1,image.height-1),radius=28,fill=(28,25,31,235))
    draw.multiline_text((50-l,35-t),text,font=font,fill="#fff8e4",align="center")
    image.save(path)


# ---------------------------------------------------------------- moving pictures inside one shot

def smooth(t):
    return f"({t})*({t})*(3-2*({t}))"


def lens(zoom,x="0.5",y="0.5",top="0",bottom="0"):
    """Camera on a flat picture. top and bottom move the upper and lower edge sideways, in widths of the picture.
    perspective samples between pixels. zoompan jumps by whole ones, which shows as jitter in slow moves."""
    left,high=f"(W-W/({zoom}))*({x})",f"(H-H/({zoom}))*({y})"
    a,b=f"{left}-W*({top})/({zoom})",f"{left}-W*({bottom})/({zoom})"
    return (f"perspective=x0='{a}':y0='{high}':x1='{a}+W/({zoom})':y1='{high}':x2='{b}':y2='{high}+H/({zoom})':"
            f"x3='{b}+W/({zoom})':y3='{high}+H/({zoom})':interpolation=cubic:eval=frame")


def cover(w,h):
    """Fill the frame. Lanczos keeps ink lines crisp when a still is smaller than the film."""
    return f"scale={w}:{h}:force_original_aspect_ratio=increase:force_divisible_by=2:flags=lanczos"


def hold(n,fps):
    return f"loop=loop={n}:size=1:start=0,settb=1/{fps},setpts=N"


def depth(pid,shot,cache,poll=None):
    """Depth planes of the shot's still as [[foot, file], ...] with the background first. Empty when it stays flat."""
    from PIL import Image
    from video_forge.studio_layers import split
    if shot.motion!="parallax" or shot.visual.endswith(MOVING) or any(x.asset for x in shot.layers):
        return []
    name=token("planes",shot.visual)
    def make(path):
        with Image.open(media(pid,shot.visual)) as image:
            from video_forge.studio_stage import flat
            planes=split(flat(image))
        if poll:
            poll()
        rows=[]
        if planes:
            back,cut=planes
            for i,(foot,plane) in enumerate([(0,back),*cut]):
                file=cache/f"{name}-{i}.png"
                temp=file.with_name(uid()+".png")
                plane.save(temp,compress_level=1)
                temp.replace(file)
                rows.append([foot,file.name])
        path.write_text(json.dumps(rows),encoding="utf8")
    rows=json.loads(keep(cache/(name+".json"),make).read_text(encoding="utf8"))
    return [[foot,cache/file] for foot,file in rows]


def camera(shot,n,flip):
    """zoom, x, y and sideways drift of the shot's camera as expressions of the frame number."""
    t=f"min(1,(on-1)/{max(n-1,1)})"
    ease=smooth(t)
    zoom,x,y,slide=f"{shot.zoom}",f"{shot.x}",f"{shot.y}","0"
    if shot.motion=="keyframes":
        zoom+=f"+({shot.end_zoom}-{shot.zoom})*{ease}"
        x+=f"+({shot.end_x}-{shot.x})*{ease}"
        y+=f"+({shot.end_y}-{shot.y})*{ease}"
    if shot.motion=="push":
        zoom+=f"+0.12*{ease}"
        if flip:
            # Two pushes in a row aim at different parts of the picture.
            x,y=".66",".38"
    if shot.motion=="pull":
        zoom+=f"+0.12*(1-{ease})"
        if flip:
            x,y=".34",".38"
    if shot.motion=="pan":
        zoom+="+0.15"
        x=f"1-{ease}" if flip else ease
    if shot.motion=="parallax":
        # Room for the drift on both sides, and a slight push.
        zoom+=f"+{2.6*DRIFT:.4f}+0.03*{ease}"
        slide=f"({'-' if flip else ''}{DRIFT}*(2*{ease}-1))"
    return zoom,x,y,slide


def pop(p):
    """Grow with a small overshoot. p runs from 0 to 1."""
    return f"(1+2.70158*pow(({p})-1,3)+1.70158*pow(({p})-1,2))"


def animated(layer,index,source,video,args_index,w,h,fps,n,drift):
    """Filters for a layer that enters, leaves, grows or moves. Returns (chain, overlay x, overlay y)."""
    span=n/fps
    start,finish=layer.start*span,layer.end*span
    move=max(.05,min(MOVE,(finish-start)*.4))
    last=layer.end_scale or layer.scale
    big=max(layer.scale,last)
    wide=max(2,round(w*big))
    clip=f"loop=loop={n}:size=1:start=0,settb=1/{fps},setpts=N" if not video else \
        f"setpts=PTS-STARTPTS+{start}/TB,fps={fps}:start_time=0,tpad=stop_mode=clone:stop_duration={span}"
    clip+=f",trim=end_frame={n}"
    angle=f"{layer.rotation}*PI/180"
    turn=f"rotate={angle}:ow=rotw({angle}):oh=roth({angle}):c=none," if layer.rotation else ""
    chain=f"scale={wide}:-2:flags=lanczos,format=rgba,{turn}"
    # The clear border gives a pop room to overshoot and moving edges something to blend with.
    chain+=f"pad=ceil(iw*1.12/2)*2+8:ceil(ih*1.12/2)*2+8:(ow-iw)/2:(oh-ih)/2:color=black@0,{clip},format=yuva444p"
    def place(t):
        """Size and top left corner in the film at time t."""
        p=f"clip(({t}-{start})/({finish}-{start}),0,1)"
        into,out=f"clip(({t}-{start})/{move},0,1)",f"clip(({finish}-{t})/{move},0,1)"
        size=f"({layer.scale/big}+({last/big}-{layer.scale/big})*{smooth(p)})"
        if layer.enter=="pop":
            size+=f"*max(.03,{pop(into)})"
        if layer.leave=="pop":
            size+=f"*max(.03,{pop(out)})"
        x=f"({layer.x}+({layer.end_x}-{layer.x})*{p}{drift.replace('on',f'(({t})*{fps}+1)') if drift else ''})"
        y=f"({layer.y}+({layer.end_y}-{layer.y})*{p})"
        for on,kind,px,py in ((into,layer.enter,layer.x,layer.y),(out,layer.leave,layer.end_x,layer.end_y)):
            if kind=="slide":
                # From the nearest side edge, slowing down as it arrives.
                x+=f"{'-' if px<.5 else '+'}{(px if px<.5 else 1-px)+big/2+.05}*pow(1-{on},3)"
        return size,x,y
    size,x,y=place(f"(on-1)/{fps}")
    # Whole pairs of pixels are moved by overlay, the rest by sampling in between.
    shift=lambda p,total,own: f"mod({total}*({p})-{own}/2+20000,2)"  # noqa: E731
    dx,dy=shift(x,w,"W"),shift(y,h,"H")
    a,b=f"W/2-(W/2+{dx})/({size})",f"H/2-(H/2+{dy})/({size})"
    c,d=f"W/2+(W/2-{dx})/({size})",f"H/2+(H/2-{dy})/({size})"
    chain+=(f",perspective=x0='{a}':y0='{b}':x1='{c}':y1='{b}':x2='{a}':y2='{d}':x3='{c}':y3='{d}':interpolation=cubic:eval=frame")
    if layer.enter=="fade":
        chain+=f",fade=t=in:st={start}:d={move}:alpha=1"
    if layer.leave=="fade":
        chain+=f",fade=t=out:st={max(0,finish-move)}:d={move}:alpha=1"
    if layer.opacity<1:
        chain+=f",colorchannelmixer=aa={layer.opacity}"
    _,x,y=place("t")
    return chain,f"2*floor((main_w*({x})-overlay_w/2)/2)",f"2*floor((main_h*({y})-overlay_h/2)/2)"


def spot(layer,w,h,fps,n):
    """The spotlight is a window moving over a large dark sheet with one soft hole. Resampling the sheet would be ten times slower."""
    start,finish=layer.start*n/fps,layer.end*n/fps
    move=max(.05,min(MOVE,(finish-start)*.4))
    p=smooth(f"clip((t-{start})/({finish}-{start}),0,1)")
    x,y=(f"({a}+({b}-{a})*{p})" for a,b in ((layer.x,layer.end_x),(layer.y,layer.end_y)))
    chain=(f"format=rgba,colorchannelmixer=aa={layer.opacity},scale={TV},format=yuva444p,{hold(n,fps)},"
           f"crop={w}:{h}:x='iw/2*(1-{x})':y='ih/2*(1-{y})',format=yuva420p,fade=t=in:st={start}:d={move}:alpha=1")
    return chain+(f",fade=t=out:st={finish-move}:d={move}:alpha=1" if layer.leave!="none" else "")


def picture(pid,shot,target,w,h,fps,n,flip=False,poll=None):
    """Inputs, filter graph and temporary files that draw one shot. The graph ends in [picture]."""
    visual=media(pid,shot.visual)
    video=visual.suffix in MOVING
    info=receipt(pid,shot.visual)["probe"]
    planes=depth(pid,shot,target.parent,poll)
    args=[]
    if planes:
        visual=planes[0][1]
    elif video:
        # A seek past the last frame yields nothing to hold.
        seconds,rate=length(info,"video")
        args+=["-ss",f"{max(0,min(shot.offset,seconds-1.5/rate)) if seconds else shot.offset:.6f}"]
    extra=[]
    if not planes and visual.suffix in (".png",".webp"):
        from PIL import Image
        from video_forge.studio_stage import flat
        with Image.open(visual) as image:
            if image.has_transparency_data:
                visual=target.with_suffix(".flat.png")
                flat(image).save(visual,compress_level=1)
                extra.append(visual)
    args+=["-i",str(visual)]
    span=n/fps
    zooming=shot.motion in ("push","pull","pan","keyframes","parallax") or shot.zoom!=1
    zoom,x,y,slide=camera(shot,n,flip)
    # A picture with spare detail moves on a larger canvas, so zooming in stays sharp.
    wide=next((i.get("width",0) for i in info["streams"] if i["codec_type"]=="video"),0)
    k=2 if zooming and not planes and wide>1.4*w else 1
    base=f"{cover(w*k,h*k)}:{TV},crop={w*k}:{h*k},setsar=1,format=yuv420p"
    if not video:
        base+=","+hold(n,fps)
    if zooming:
        base+=f",fps={fps}" if video else ""
        # The ground runs towards the viewer: the lower a point is, the nearer and the faster it moves.
        base+=","+(lens(zoom,x,y,f"-.35*{slide}",f".65*{slide}") if planes else lens(zoom,x,y,"0","0"))
        base+=f",scale={w}:{h}:flags=lanczos" if k>1 else ""
    base+=f",fps={fps},tpad=stop_mode=clone:stop_duration={span},trim=end_frame={n},setpts=PTS-STARTPTS"
    graph=[f"[0:v]{base}[base]"]
    last="base"
    inputs=1
    for i,(foot,file) in enumerate(planes[1:]):
        args+=["-i",str(file)]
        # A figure moves exactly as fast as the ground it stands on.
        graph.append(f"[{inputs}:v]{cover(w,h)},crop={w}:{h},setsar=1,format=rgba,scale={TV},format=yuva420p,{hold(n,fps)},"
                     f"{lens(zoom,x,y,f'{foot-.35:.4f}*{slide}',f'{foot-.35:.4f}*{slide}')},trim=end_frame={n}[plane{i}]")
        graph.append(f"[{last}][plane{i}]overlay=eof_action=repeat[deep{i}]")
        last=f"deep{i}"
        inputs+=1
    if shot.motion=="fade":
        graph.append(f"[{last}]fade=in:0:{min(n//2,8)},fade=out:{max(0,n-8)}:8[faded]")
        last="faded"
    for i,layer in enumerate(shot.layers):
        start,finish=layer.start*span,layer.end*span
        moving=False
        if layer.asset:
            source=media(pid,layer.asset)
            moving=source.suffix in MOVING
        elif layer.mark:
            from video_forge import studio_layers as drawn
            moving=layer.mark!="spotlight"
            source=target.with_suffix(f".{i}"+(".nut" if moving else ".png"))
            if moving:
                count=max(2,min(n,round(drawn.DRAWN*fps)))
                drawn.movie((drawn.draw_mark(layer.mark,w*layer.scale,min(w,h),(j+1)/count) for j in range(count)),source,fps)
            else:
                drawn.spotlight(w*layer.scale,w,h).save(source,compress_level=1)
            extra.append(source)
        else:
            source=target.with_suffix(f".{i}.png")
            title_image(layer,source)
            extra.append(source)
        args+=["-i",str(source)]
        # Cut-outs over a still are depth planes of their own: later layers are nearer.
        drift=f"+{.55+.25*min(i,3)}*{slide}" if shot.motion=="parallax" and layer.asset and (layer.x,layer.y)==(layer.end_x,layer.end_y) else ""
        if layer.mark=="spotlight":
            graph.append(f"[{inputs}:v]{spot(layer,w,h,fps,n)}[layer{i}]")
            graph.append(f"[{last}][layer{i}]overlay=enable='between(t,{start},{finish})'[over{i}]")
            last=f"over{i}"
            inputs+=1
            continue
        if drift or layer.enter!="none" or layer.leave!="none" or layer.end_scale or (layer.x,layer.y)!=(layer.end_x,layer.end_y):
            chain,x,y=animated(layer,i,source,moving,inputs,w,h,fps,n,drift)
            graph.append(f"[{inputs}:v]{chain}[layer{i}]")
        else:
            x,y=f"main_w*{layer.x}-overlay_w/2",f"main_h*{layer.y}-overlay_h/2"
            angle=f"{layer.rotation}*PI/180"
            graph.append(f"[{inputs}:v]scale={max(2,round(w*layer.scale))}:-2:flags=lanczos,format=rgba,"
                         f"rotate={angle}:ow=rotw({angle}):oh=roth({angle}):c=none,colorchannelmixer=aa={layer.opacity},"
                         f"scale={TV},format=yuva420p,setpts=PTS-STARTPTS+{start}/TB[layer{i}]")
        graph.append(f"[{last}][layer{i}]overlay=x='{x}':y='{y}':enable='between(t,{start},{finish})'[over{i}]")
        last=f"over{i}"
        inputs+=1
    # Overlays longer than the shot would otherwise extend it.
    graph.append(f"[{last}]trim=end_frame={n},setpts=PTS-STARTPTS[picture]")
    return args,graph,extra


def last_frame(pid,shot,target,w,h,fps,n,flip=False,poll=None):
    """The frame a transition starts from, stored without loss."""
    args,graph,extra=picture(pid,shot,target,w,h,fps,n,flip,poll)
    graph.append(f"[picture]trim=start_frame={n-1},setpts=PTS-STARTPTS[last]")
    drawn=drawing(graph,target,extra)
    try:
        run(*FFMPEG,*args,*drawn,"-map","[last]","-frames:v","1","-c:v","ffv1",*TAGS,str(target),poll=poll)
    finally:
        for path in extra:
            path.unlink(missing_ok=True)


def transition(kind,k,fps):
    """Filters that lead from the frame [before] to the shot [new] within its first k frames."""
    # blend counts N from 1 but n from 0.
    p=f"(N/{k+1})"
    if kind=="crossfade":
        return f"blend=all_expr='B+(A-B)*N/{k+1}+.5':enable='lt(n,{k})'"
    if kind in ("black","white"):
        def through(level):
            return f"if(lt({p},.5),B+({level}-B)*2*{p},{level}+(A-{level})*(2*{p}-1))+.5"
        return f"blend=c0_expr='{through(16 if kind=='black' else 235)}':c1_expr='{through(128)}':c2_expr='{through(128)}':enable='lt(n,{k})'"
    if kind=="wipe":
        soft=.07
        return f"blend=all_expr='B+(A-B)*clip(({smooth(p)}*{1+soft}-X/W)/{soft},0,1)+.5':enable='lt(n,{k})'"
    # The old picture is pulled away to the left and uncovers the new one.
    return f"overlay=x='-main_w*{smooth(f'((n+1)/{k+1})')}':y=0:enable='lt(n,{k})'"


@lru_cache(maxsize=1)
def nvenc():
    """Whether this PC can encode with the graphics card. Asked once, with a real test."""
    try:
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"test.mp4"
            run(*FFMPEG,"-f","lavfi","-i","testsrc2=s=640x360:r=24:d=0.5","-pix_fmt","yuv420p",*coder("nvenc",True,640,360),str(path),timeout=30)
            return int(probe(path)["streams"][0].get("nb_frames",0))==12
    except (ValueError,OSError,KeyError,IndexError):
        return False


def coder(encoder,preview,w,h):
    if encoder=="nvenc":
        cq="25" if preview else "20" if min(w,h)<1440 else "22"
        return ["-c:v","h264_nvenc","-preset","p4" if preview else "p6","-tune","hq","-rc","vbr","-cq",cq,"-b:v","0",
                "-spatial-aq","1","-temporal-aq","1","-profile:v","high","-bf","2"]
    crf,preset=("21","veryfast") if preview else ("17" if min(w,h)<1440 else "18","fast" if min(w,h)<2160 else "veryfast")
    return ["-c:v","libx264","-preset",preset,"-crf",crf,"-threads","4"]


def encoder_for(cut):
    """Automatic means x264. Measured on an RTX 5080 with 16 drawn shots: h264_nvenc saved a quarter of the time at 1080p
    and almost nothing at 2160p, was slower for previews, and made files 1.7 to 2.6 times as large. At equal size its
    VMAF was .2 to .6 points lower."""
    return "nvenc" if cut.encoder=="nvenc" and nvenc() else "x264"


class CardFailed(ValueError):
    """The graphics card encoder gave up. The film is then made with x264 from start to end."""


@lru_cache(maxsize=1)
def graph_option():
    """How this ffmpeg reads a filter graph from a file. Version 7 renamed the option and version 8 warns about the old one."""
    return "-/filter_complex" if b"-/filter_complex" in run("ffmpeg","-hide_banner","-h","full",timeout=30) else "-filter_complex_script"


def drawing(graph,target,extra):
    """The filter graph as arguments. Windows refuses long commands, which many moving layers easily reach."""
    text=";".join(graph)
    if len(text)<16000:
        return ["-filter_complex",text]
    path=target.with_suffix(".graph.txt")
    path.write_text(text,encoding="utf8")
    extra.append(path)
    return [graph_option(),str(path)]


def segment(pid,shot,target,w,h,fps,n,before=None,words=None,captions="off",preview=True,poll=None,*,flip=False,encoder="x264",remind=None):
    """Encode exactly n silent frames of one shot. remind=(frame, picture file) lays the subscribe reminder on top."""
    args,graph,extra=picture(pid,shot,target,w,h,fps,n,flip,poll)
    last="picture"
    inputs=args.count("-i")
    k=max(1,min(JOINS.get(shot.transition,FADE),n-1))
    if before:
        args+=["-i",str(before)]
        graph.append(f"[{inputs}:v]loop=loop={k}:size=1:start=0,settb=1/{fps},setpts=N,trim=end_frame={k}[before]")
        graph.append(f"[{last}][before]{transition(shot.transition,k,fps)}[joined]")
        last="joined"
        inputs+=1
    elif shot.transition in ("black","white"):
        graph.append(f"[{last}]fade=t=in:s=0:n={k}:c={shot.transition}[joined]")
        last="joined"
    if remind:
        args+=["-i",str(remind[1])]
        graph.append(f"[{inputs}:v]scale={TV},format=yuva444p,setpts=PTS-STARTPTS+{remind[0]/fps}/TB[remind]")
        graph.append(f"[{last}][remind]overlay=x=0:y=main_h*{.12 if h>w else .06}:eof_action=pass[reminded]")
        last="reminded"
    if words and captions!="off":
        text=target.with_suffix(".ass")
        subtitles(words,captions,w,h,n/fps,text)
        extra.append(text)
        graph.append(f"[{last}]ass=f={text.name}:fontsdir=fonts[text]")
        last="text"
    graph.append(f"[{last}]format=yuv420p,setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709[out]")
    drawn=drawing(graph,target,extra)
    command=lambda code: run(*FFMPEG,"-filter_complex_threads","4",*args,*drawn,"-map","[out]","-frames:v",str(n),  # noqa: E731
                             *code,*TAGS,str(target),poll=poll,cwd=target.parent)
    try:
        try:
            command(coder(encoder,preview,w,h))
        except ValueError as exc:
            if encoder=="nvenc" and re.search(r"nvenc|NVENC|CUDA|encode session|opening encoder",str(exc)):
                raise CardFailed(str(exc)) from exc
            raise
    finally:
        for path in extra:
            path.unlink(missing_ok=True)
    made=int(probe(target)["streams"][0].get("nb_frames",0))
    if made!=n:
        target.unlink()
        raise (CardFailed if encoder=="nvenc" else ValueError)(f"drew {made} of {n} frames")


# ---------------------------------------------------------------- sound

STEREO=f"aresample={RATE},aformat=sample_fmts=fltp:channel_layouts=stereo"


def voice(pid,shot,target,fps,n,poll=None):
    """Narration as PCM with exactly the length of n frames."""
    from video_forge.studio_audio import CLEAN
    clean=CLEAN+"," if shot.clean_audio else ""
    # The filter needs a moment before the offset to learn the noise, so the cut comes after it.
    seek=[] if clean else ["-ss",str(shot.audio_offset)]
    cut=f"atrim=start={shot.audio_offset},asetpts=PTS-STARTPTS," if clean else ""
    run(*FFMPEG,*seek,"-i",str(media(pid,shot.audio)),"-af",
        f"{clean}{cut}{STEREO},volume={shot.gain},apad,atrim=end_sample={n*RATE//fps}","-c:a","pcm_s16le",str(target),poll=poll)


def played(shot):
    """Every effect of a shot as (asset, start in seconds, gain)."""
    return ([(shot.effect,0,shot.effect_gain)] if shot.effect else [])+[(s.asset,s.at,s.gain) for s in shot.sounds]


def effects(pid,shot,target,fps,n,poll=None):
    """All effects of a shot in one PCM file. It may be a little longer than the shot, so nothing is cut off sharply."""
    span=n/fps
    args,graph,names=[],[],[]
    for i,(asset,at,gain) in enumerate(e for e in played(shot) if e[1]<span):
        args+=["-i",str(media(pid,asset))]
        graph.append(f"[{i}:a]{STEREO},volume={gain},adelay={round(at*1000)}:all=1[e{i}]")
        names.append(f"[e{i}]")
    if not names:
        args,names=["-f","lavfi","-i",f"anullsrc=r={RATE}:cl=stereo:d=0.01"],["[0:a]"]
    mix=f"{''.join(names)}amix=inputs={len(names)}:duration=longest:normalize=0[all];[all]" if len(names)>1 else names[0]
    graph.append(f"{mix}atrim=end={span+TAIL:.6f},afade=t=out:st={span:.6f}:d={TAIL}[out]")
    run(*FFMPEG,*args,"-filter_complex",";".join(graph),"-map","[out]","-c:a","pcm_s16le",str(target),poll=poll)


def join(clips,target,fps):
    """Lay PCM files end to end. Sample counts are exact, so sound cannot drift however many shots there are.
    A file that is longer than its shot rings on into the next one. None is silence."""
    import numpy as np
    rest=np.zeros((0,2),np.int32)
    with wave.open(str(target),"wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(RATE)
        for path,n in clips:
            wanted=n*RATE//fps
            data=np.zeros((0,2),np.int32)
            if path:
                with wave.open(str(path)) as clip:
                    data=np.frombuffer(clip.readframes(clip.getnframes()),"<i2").reshape(-1,2).astype(np.int32)
            # A seek beyond the end of a recording gives no samples at all.
            line=np.zeros((max(wanted,len(data),len(rest)),2),np.int32)
            line[:len(data)]+=data
            line[:len(rest)]+=rest
            out.writeframesraw(np.clip(line[:wanted],-32768,32767).astype("<i2").tobytes())
            rest=line[wanted:]


def token(*parts):
    return hashlib.sha256(json.dumps([VERSION,*parts],sort_keys=True).encode()).hexdigest()


def look(shot,flip=False):
    return [shot.model_dump(include={"visual","offset","motion","zoom","end_zoom","x","y","end_x","end_y","layers"}),flip]


def vary(shots):
    """Which shots mirror their camera move, because the shot before makes the same one."""
    out=[]
    for i,s in enumerate(shots):
        plain=s.motion in ("push","pull","pan","parallax") and (s.x,s.y,s.zoom)==(.5,.5,1)
        out.append(plain and i>0 and shots[i-1].motion==s.motion and not out[-1])
    return out


def reminder_place(cut,rows,fps):
    """(row, first frame, frames) for the subscribe reminder: a long calm shot in the last fifth, never the final seconds."""
    from video_forge.studio_layers import REMINDER
    total=sum(r["frames"] for r in rows)
    best=None
    for i,r in enumerate(rows):
        start=max(0,math.ceil(total*.8)-r["first"])
        # Keep clear of a transition, and leave the very end to the end screen.
        start=max(start,JOINS.get(r["shot"].transition,0)+round(.4*fps))
        room=min(r["frames"],total-r["first"]-round(1.5*fps))-start
        if room>=2.6*fps:
            score=(min(room,round(REMINDER*fps)),not r["shot"].layers,-i)
            if best is None or score>best[0]:
                best=(score,i,start,score[0])
    return best and best[1:]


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


def accent(cut):
    """The film's own strong colour for the reminder, or the ink cartoon red."""
    for color in cut.style_bible.palette:
        found=re.search(r"#([0-9a-fA-F]{6})\b",color)
        if found:
            r,g,b=(int(found[1][i:i+2],16) for i in (0,2,4))
            # Pale and nearly black colours would not carry the bell.
            if max(r,g,b)-min(r,g,b)>70 and 60<(r*299+g*587+b*114)/1000<190:
                return found[0].lower()
    return "#e25036"


def reminder_film(cut,path,w,h,fps,count):
    from video_forge.studio_layers import REMINDER, movie, reminder, reminder_size
    size=reminder_size(w,h)
    # A shorter place skips the quiet middle. The way in and out stay the same.
    lost=max(0,REMINDER-count/fps)
    movie((reminder(t if t<REMINDER-.5-lost else t+lost,size,accent(cut)) for t in (i/fps for i in range(count))),path,fps)


def background(pid,cut,out,target,seconds,poll):
    """Music as long as the film: repeated without a join, turned down under the voice and faded out."""
    from video_forge import studio_audio
    looped=bool(receipt(pid,cut.music)["source"].get("loop"))
    bed=keep(ROOT/"cache"/pid/(token("music",cut.music,round(seconds,3))+".wav"),
             lambda path:studio_audio.bed(media(pid,cut.music),seconds,path,looped))
    graph=f"[0:a]{STEREO},volume={cut.music_gain}[bed]"
    args=["-i",str(bed)]
    last="bed"
    if cut.duck:
        # Only the voice turns the music down. Effects would make it pump.
        args+=["-i",str(out/"voice.wav")]
        graph+=";[bed][1:a]sidechaincompress=threshold=0.04:ratio=4:attack=20:release=500[low]"
        last="low"
    graph+=f";[{last}]afade=t=out:st={max(0,seconds-2):.6f}:d={min(2,seconds):.6f},apad,atrim=end_sample={round(seconds*RATE)}[out]"
    run(*FFMPEG,*args,"-filter_complex",graph,"-map","[out]","-c:a","pcm_s16le",str(target),timeout=1800,poll=poll)


def master(cut,out,stems,poll):
    """Mix the stems, set the loudness in two passes and join the picture."""
    args=[x for path in stems for x in ("-i",str(path))]
    graph="".join(f"[{i}:a]" for i in range(len(stems)))+(f"amix=inputs={len(stems)}:duration=first:normalize=0[mix]" if len(stems)>1 else "anull[mix]")
    norm="loudnorm=I=-15:TP=-2:LRA=11"
    report=run("ffmpeg","-v","info","-nostats","-nostdin",*args,"-filter_complex",graph+";[mix]ebur128=peak=true:framelog=quiet[a]",
               "-map","[a]","-f","null","-",timeout=3600,poll=poll,log=True).decode("utf8","replace").rpartition("Summary:")[2]
    level={a:float(re.search(rf"\b{b}:\s+(\S+)",report)[1]) for a,b in
           dict(measured_I="I",measured_thresh="Threshold",measured_LRA="LRA",measured_TP="Peak").items()}
    if level["measured_TP"]<-90:
        # Silence has no loudness. loudnorm would turn it into invalid samples.
        norm="anull"
    # Less than .4 s of sound has no measured loudness either.
    elif level["measured_I"]>-69 and math.isfinite(level["measured_TP"]):
        norm+=":linear=true:"+":".join(f"{a}={b}" for a,b in level.items())
    film=out/"film.mp4"
    # Joining rounds each clip start to a microsecond. Put every frame back on the exact grid.
    # Decode times run evenly two frames ahead, the most either encoder reorders. Very short clips would leave holes otherwise.
    grid=f"pts=round(PTS*TB*{cut.fps})/({cut.fps}*TB):dts=(N-2)/({cut.fps}*TB)"
    run(*FFMPEG,*args,"-f","concat","-safe","0","-i",str(out/"segments.txt"),
        "-filter_complex",graph+f";[mix]{norm},aresample={RATE}[a]","-map",f"{len(stems)}:v","-map","[a]",
        "-c:v","copy","-bsf:v","setts="+grid,"-c:a","aac","-b:a","192k","-movflags","+faststart",str(film),timeout=3600,poll=poll)
    return film


def render(pid,revision,cut:Cut,preview,progress,shots=None):
    """Render the cut and return the export key. shots=(first,last) previews a range, counted from 1."""
    try:
        return produce(pid,revision,cut,preview,progress,shots)
    except CardFailed:
        # Mixing two encoders in one file breaks some players, so everything is encoded again.
        progress(0,"The graphics card could not encode this film. Using the processor instead")
        return produce(pid,revision,cut.model_copy(update=dict(encoder="x264")),preview,progress,shots)


def produce(pid,revision,cut,preview,progress,shots=None):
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
    encoder=encoder_for(cut)
    mirrored=vary(cut.shots)
    rows=[]
    t=0
    frames=0
    for number,s in chosen:
        t+=s.duration
        n=max(1,round(t*fps)-frames)
        rows.append(dict(number=number,shot=s,first=frames,frames=n,words=timed_words(pid,s,n/fps),flip=mirrored[number-1]))
        frames+=n
    remind=reminder_place(cut,rows,fps) if cut.subscribe!="off" and not shots else None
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
            if s.transition!="cut" and i:
                past=rows[i-1]
                mix=[s.transition,token("last",w,h,fps,past["frames"],look(past["shot"],past["flip"]))]
                before=keep(cache/(mix[1]+".nut"),lambda path:last_frame(pid,past["shot"],path,w,h,fps,past["frames"],past["flip"],poll))
            elif s.transition in ("black","white"):
                mix=[s.transition]
            words=row["words"] if cut.captions!="off" else None
            tag=None
            if remind and remind[0]==i:
                tag=(remind[1],keep(cache/(token("reminder",w,h,fps,remind[2],accent(cut))+".nut"),lambda path:reminder_film(cut,path,w,h,fps,remind[2])))
            clip=keep(cache/(token("picture",preview,encoder,size,look(s,row["flip"]),mix,words and [cut.captions,words],tag and [tag[0],tag[1].name])+".mp4"),
                      lambda path:segment(pid,s,path,*size,before,words,cut.captions,preview,poll,flip=row["flip"],encoder=encoder,remind=tag))
            speech=keep(cache/(token("voice",fps,n,s.audio,s.audio_offset,s.gain,s.clean_audio)+".wav"),lambda path:voice(pid,s,path,fps,n,poll))
            noise=keep(cache/(token("effects",fps,n,played(s))+".wav"),lambda path:effects(pid,s,path,fps,n,poll)) if played(s) else None
            return clip,speech,noise
        except (InterruptedError,CardFailed):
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
                                                  for (c,*_),r in zip(clips,rows)),encoding="utf8")
        join([(v,r["frames"]) for (_,v,_),r in zip(clips,rows)],out/"voice.wav",fps)
        join([(e,r["frames"]) for (*_,e),r in zip(clips,rows)],out/"effects.wav",fps)
        stems=[out/"voice.wav"]+([out/"effects.wav"] if any(e for *_,e in clips) else [])
        if cut.music:
            background(pid,cut,out,out/"music.wav",frames/fps,lambda:progress(95,"Fitting the music"))
            stems.append(out/"music.wav")
        else:
            join([(None,r["frames"]) for r in rows],out/"music.wav",fps)
        film=master(cut,out,stems,lambda:progress(96,"Setting loudness and joining the film"))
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
        for name in ("voice","effects","music"):
            (out/f"{name}.wav").unlink()
    return key
