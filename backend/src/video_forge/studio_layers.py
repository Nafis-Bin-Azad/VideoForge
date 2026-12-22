"""Pictures drawn for the renderer: depth planes of a still, hand-drawn marks and the subscribe reminder."""
from collections import deque
from functools import lru_cache
from math import ceil, cos, pi, sin

import numpy as np
from PIL import Image, ImageFilter

PLANES=3        # background and at most two cut-out planes


# ---------------------------------------------------------------- depth from one drawing

def grow(mask,times):
    """Widen a mask by one pixel per step, alternating shapes so that corners stay round."""
    image=Image.fromarray(mask.astype(np.uint8)*255)
    for i in range(times):
        image=image.filter(ImageFilter.MaxFilter(3)) if i%2 else image.filter(ImageFilter.Kernel((3,3),(0,1,0,1,1,1,0,1,0),1))
    return np.asarray(image)>127


def shrink(mask,times):
    return ~grow(~mask,times)


def runs(free,seen):
    """Spread along rows: a free stretch that touches a seen pixel becomes seen."""
    h,w=free.shape
    wall=~free
    # Every wall starts a new stretch, and so does every row.
    names=np.cumsum(wall.ravel()|(np.arange(h*w)%w==0))
    hit=np.zeros(names[-1]+1,bool)
    hit[names[(seen&free).ravel()]]=True
    return hit[names].reshape(h,w)&free


def flood(free):
    """Free pixels that are connected to the border of the picture."""
    seen=np.zeros_like(free)
    seen[0]=seen[-1]=seen[:,0]=seen[:,-1]=True
    seen&=free
    count=-1
    for _ in range(200):
        seen=runs(free,seen)
        seen=runs(free.T,seen.T).T
        now=int(seen.sum())
        if now==count:
            break
        count=now
    return seen


def pieces(mask):
    """Connected parts of a small mask as boolean arrays, largest first."""
    h,w=mask.shape
    left=mask.copy()
    out=[]
    for y,x in zip(*np.nonzero(mask)):
        if not left[y,x]:
            continue
        part=np.zeros_like(mask)
        queue=deque([(y,x)])
        left[y,x]=False
        while queue:
            b,a=queue.popleft()
            part[b,a]=True
            for d,c in ((b-1,a),(b+1,a),(b,a-1),(b,a+1)):
                if 0<=d<h and 0<=c<w and left[d,c]:
                    left[d,c]=False
                    queue.append((d,c))
        out.append(part)
    return sorted(out,key=lambda p:-int(p.sum()))


def enlarge(small,shape):
    return np.asarray(Image.fromarray(small.astype(np.uint8)*255).resize((shape[1],shape[0]),Image.Resampling.NEAREST))>127


def ink(image):
    """Outlines of a cartoon as (dark lines and solid black, the same with hard colour edges)."""
    gray=image.convert("L")
    wide=gray
    for _ in range(9):
        wide=wide.filter(ImageFilter.MaxFilter(3))
    for _ in range(9):
        wide=wide.filter(ImageFilter.MinFilter(3))
    tone=np.asarray(gray,np.int16)
    dark=(np.asarray(wide,np.int16)-tone>42)|(tone<62)
    out=dark.copy()
    colour=np.asarray(image,np.int16)
    out[:,1:-1]|=np.abs(colour[:,2:]-colour[:,:-2]).max(2)>70
    out[1:-1]|=np.abs(colour[2:]-colour[:-2]).max(2)>70
    return dark,out


def cutouts(image):
    """Masks of the things that stand in front, nearest last, each with the height where it meets the ground.
    Returns [] when the drawing gives no clear answer."""
    h,w=image.height,image.width
    # Night scenes hide their outlines. Half a figure in front looks worse than no depth at all.
    if np.median(np.asarray(image.convert("L")))<96:
        return []
    # Closing pinholes in the outlines keeps the background from leaking into a figure.
    dark,lines=ink(image)
    front=~flood(~grow(lines,1))
    # The border between two colours stops the background from leaking in, but it is no thing by itself.
    front&=grow(dark,2)|grow(shrink(front,3),4)
    core=shrink(front,7)
    if not core.any():
        return []
    # Grow back from the solid parts, so horizon lines only leave a short stub on whatever they touch.
    solid=core
    for _ in range(4):
        solid=grow(solid,9)&front
    def tiny(mask,level):
        return np.asarray(Image.fromarray(mask.astype(np.uint8)*255).resize((w//4,h//4),Image.Resampling.BOX))>level
    # Whatever is not tied to scenery is taken whole, with every thin arm, leg and hair.
    small=tiny(solid,90)
    for part in pieces(tiny(front,60)):
        columns=np.flatnonzero(part.any(0))
        if columns[0]>1 and columns[-1]<part.shape[1]-2 and columns[-1]-columns[0]<.8*part.shape[1] and (part&small).any():
            small|=part
    near=small
    for part in pieces(tiny(front,60)&~small):
        # Loose hands, sparks and drops travel with the figure beside them.
        columns,rows=np.flatnonzero(part.any(0)),np.flatnonzero(part.any(1))
        if columns[-1]-columns[0]<.1*part.shape[1] and rows[-1]-rows[0]<.16*part.shape[0] and (grow(part,15)&near).any():
            small=small|part
    found=[]
    for part in pieces(grow(small,1)):
        share=part.mean()
        if share<.004:
            continue
        rows=np.flatnonzero(part.any(1))
        columns=np.flatnonzero(part.any(0))
        # Something as wide as the picture is scenery.
        if columns[-1]-columns[0]>.94*part.shape[1]:
            return []
        found.append((min(1.12,(rows[-1]+1)/part.shape[0]+(.1 if rows[-1]>=part.shape[0]-2 else 0)),part))
    total=sum(p.mean() for _,p in found)
    if not found or not .012<total<.62:
        return []
    found.sort(key=lambda x:x[0])
    # Things that meet the ground at about the same height share a plane.
    planes=[]
    for foot,part in found:
        if planes and (foot-planes[-1][0]<.1 or len(planes)==PLANES-1):
            old,mask=planes[-1]
            a,b=mask.sum(),part.sum()
            planes[-1]=((old*a+foot*b)/(a+b),mask|part)
        else:
            planes.append((foot,part))
    return [(float(foot),enlarge(grow(mask,1),(h,w))&front) for foot,mask in planes]


def patch(pixels,hole):
    """Fill what was behind the cut-outs from the same row. Horizons and ground lines simply continue."""
    h,w,_=pixels.shape
    x=np.arange(w)
    out=pixels.astype(np.float32).copy()
    known=~hole
    last=np.where(known,x,-1)
    left=np.maximum.accumulate(last,1)
    following=np.where(known,x,w)
    right=np.minimum.accumulate(following[:,::-1],1)[:,::-1]
    rows=np.arange(h)[:,None]
    empty=(left<0)&(right>=w)
    a=np.where(left<0,np.minimum(right,w-1),left)
    b=np.where(right>=w,np.maximum(left,0),right)
    u=((x-a)/np.maximum(1,b-a))[...,None]
    # Hold each side's colour near its edge and change over in the middle, which is never seen.
    u=np.clip((u-.35)/.3,0,1)
    soft=np.asarray(Image.fromarray(pixels).filter(ImageFilter.BoxBlur(2)),np.float32)
    filled=soft[rows,a]*(1-u)+soft[rows,b]*u
    out[hole]=filled[hole]
    if empty.any():
        out[empty]=pixels[known].mean(0) if known.any() else 0
    blurred=np.asarray(Image.fromarray(out.astype(np.uint8)).filter(ImageFilter.GaussianBlur(2.5)),np.float32)
    out[hole]=blurred[hole]
    return out.astype(np.uint8)


def split(image):
    """Depth planes of a drawing: (background, [(foot, cut-out), ...]) or None when it has no clear foreground."""
    image=image.convert("RGB")
    pixels=np.asarray(image)
    planes=cutouts(image)
    if not planes:
        return None
    everything=np.logical_or.reduce([m for _,m in planes])
    back=Image.fromarray(patch(pixels,grow(everything,5)))
    out=[]
    for foot,mask in planes:
        soft=Image.fromarray(grow(mask,1).astype(np.uint8)*255).filter(ImageFilter.GaussianBlur(.8))
        plane=image.convert("RGBA")
        plane.putalpha(soft)
        out.append((foot,plane))
    return back,out


# ---------------------------------------------------------------- hand-drawn marks

DRAWN=.6        # seconds a mark takes to appear


def stretch(points,share):
    """The first part of a line, cut at an exact length so that drawing looks even."""
    if share>=1:
        return points
    steps=[((c-a)**2+(d-b)**2)**.5 for (a,b),(c,d) in zip(points,points[1:])]
    left=share*sum(steps)
    out=points[:1]
    for (a,b),(c,d),step in zip(points,points[1:],steps):
        if left<=step:
            u=left/max(step,1e-6)
            return [*out,(a+(c-a)*u,b+(d-b)*u)]
        left-=step
        out.append((c,d))
    return out


def strokes(mark,w,h):
    """Lines of a mark inside its box, in drawing order, each with its share of the time."""
    if mark=="circle":
        # One turn and a bit, a little off its own start, as a pen does it.
        a=[-2.1+(2*pi+.55)*i/72 for i in range(73)]
        return [([(w/2+w*.44*(1-.028*i/72)*cos(t)*(1+.018*sin(2*t+.6)),h/2+h*.42*(1+.05*i/72)*sin(t+.05)*(1+.02*sin(3*t)))
                  for i,t in enumerate(a)],1)]
    if mark=="underline":
        first=[(w*(.04+.92*i/24),h*(.42-.12*i/24)+h*.07*sin(.7*i)) for i in range(25)]
        second=[(w*(.94-.62*i/24),h*(.36+.32*i/24)+h*.05*sin(.8*i+1)) for i in range(25)]
        return [(first,.6),(second,.4)]
    shaft=[(w*(.05+.85*i/24),h*(.62-.34*sin(pi*i/24)*.8-.1*i/24)) for i in range(25)]
    x,y=shaft[-1]
    return [(shaft,.62),([(x,y),(x-w*.2,y-h*.33)],.19),([(x,y),(x-w*.235,y+h*.2)],.19)]


def box(mark,width):
    return max(8,round(width)),max(8,round(width*{"circle":.68,"underline":.13,"arrow":.42}.get(mark,.75)))


def draw_mark(mark,width,frame,progress,color="#e25036"):
    """One picture of a mark. width is its size in the film, frame the short side of the film."""
    from video_forge.studio_stage import PAPER, Pen
    w,h=box(mark,width)
    k=2 if width<900 else 1.5
    pen=max(3,frame*.0105)
    edge=ceil(pen*1.6)
    size=(ceil((w+2*edge)*k),ceil((h+2*edge)*k))
    shape,rim=Image.new("L",size),Image.new("L",size)
    done=0
    for points,share in strokes(mark,w,h):
        part=min(1,max(0,(progress-done)/share))
        done+=share
        if part<=0:
            continue
        points=[((x+edge)*k,(y+edge)*k) for x,y in stretch(points,part)]
        for image,wide in ((rim,pen*1.75),(shape,pen)):
            Pen(image).stroke(points,wide*k,255)
    # A thin light rim keeps the mark readable on dark pictures.
    picture=Image.new("RGBA",size,color)
    picture.paste(PAPER,(0,0,*size))
    picture.paste(color,(0,0),shape)
    picture.putalpha(Image.eval(rim,lambda v:round(v*.8)))
    alpha=np.maximum(np.asarray(picture.getchannel("A")),np.asarray(shape))
    picture.putalpha(Image.fromarray(alpha))
    out=(2*ceil(size[0]/k/2),2*ceil(size[1]/k/2))
    return picture.resize(out,Image.Resampling.LANCZOS)


def spotlight(width,w,h):
    """A dark sheet with a soft hole, twice as large as the film so that it can move."""
    from video_forge.studio_stage import INK
    from PIL import ImageDraw
    # A quarter of the size is enough for something this soft.
    size=(w//2,h//2)
    hole=Image.new("L",size,150)
    x,y=width*.25/2,width*.75*.25/2
    ImageDraw.Draw(hole).ellipse((size[0]/2-x,size[1]/2-y,size[0]/2+x,size[1]/2+y),0)
    sheet=Image.new("RGBA",size,INK)
    sheet.putalpha(hole.filter(ImageFilter.GaussianBlur(max(1.5,width*.018))))
    return sheet.resize((2*w,2*h),Image.Resampling.BICUBIC)


# ---------------------------------------------------------------- subscribe reminder

REMINDER=4.4    # seconds from first to last frame


def reminder_size(w,h):
    width=round(w*(.42 if h>w else .2)/2)*2
    return width,round(width*.27/2)*2


def reminder(t,size,color="#e25036"):
    """A small paper tag with a bell that pops in, rings once and slips away."""
    from video_forge.studio_stage import INK, WHITE, Pen, clamp, ease
    w,h=size
    k=2
    image=Image.new("RGBA",(w*k,h*k),(40,35,42,0))
    unit=h*k/100
    wide=w*k/unit
    # It slides in from the left edge and leaves the same way.
    away=(1-ease(t,0,.45))+ease(t,REMINDER-.4,REMINDER)
    if away>=1:
        return image.resize(size)
    settle=5*sin(16*t)*(1-ease(t,.35,.8))*(t>.3)
    p=Pen(image,-away*w*k*1.05+settle*unit*.4,0,unit,boil=1+int(t*8)%4)
    p.poly([(9,17),(wide-6,12),(wide-9,92),(13,96)],"#c79352")
    p.poly([(5,10),(wide-10,6),(wide-13,86),(8,90)],WHITE,INK,4)
    # The words appear as if somebody underlines them.
    p.text(wide*.6,43,"Subscribe",43,INK)
    line=clamp((t-.75)/.5)
    if line>0:
        p.line(stretch([(wide*.6-98+196*i/16,71+2.5*sin(i*.9)) for i in range(17)],line),5,color)
    ring=sin(24*(t-1.4))*(1-ease(t,1.4,2.7)) if t>1.4 else 0
    bell=p.local(58,20)
    def turn(x,y):
        a=.3*ring
        return x*cos(a)-y*sin(a),x*sin(a)+y*cos(a)
    bell.dot(*turn(0,53),7,INK)
    bell.poly([turn(x,y) for x,y in ((-26,47),(-19,38),(-17,20),(-11,8),(0,3),(11,8),(17,20),(19,38),(26,47))],color,INK,4.5)
    bell.dot(*turn(0,2),4,INK)
    if t>1.4:
        for side in (-1,1):
            for i in (0,1):
                r=36+9*i
                fade=1-ease(t,2.0,2.7)
                if fade>.1:
                    bell.arc((side*r*.8,12-3*i),(side*r,24),(side*r*.8,37+3*i),3.2*fade,INK)
    return image.resize(size,Image.Resampling.LANCZOS)


@lru_cache(maxsize=1)
def silent():
    import subprocess
    return getattr(subprocess,"CREATE_NO_WINDOW",0)


def movie(pictures,target,fps):
    """Store transparent pictures without loss, for the renderer to lay over a shot."""
    import subprocess
    pictures=iter(pictures)
    first=next(pictures)
    proc=subprocess.Popen(["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","rgba","-s",f"{first.width}x{first.height}","-r",str(fps),
                           "-i","pipe:0","-c:v","ffv1","-pix_fmt","bgra",str(target)],stdin=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=silent())
    try:
        proc.stdin.write(first.tobytes())
        for picture in pictures:
            proc.stdin.write(picture.tobytes())
        _,errors=proc.communicate(timeout=120)
    except BaseException:
        proc.kill()
        proc.communicate()
        raise
    if proc.returncode:
        raise ValueError(errors.decode("utf8","replace")[-300:] or "Drawing an overlay failed")
    return target
