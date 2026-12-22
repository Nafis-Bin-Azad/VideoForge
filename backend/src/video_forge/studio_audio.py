"""Sound that VideoForge makes itself: built-in effects, background music, a second narrator and word times.

The effects are synthesised here, sample by sample, so nothing has to be downloaded or licensed and
the same name always gives the same file.
"""
import hashlib
import importlib.util
import json
import math
import re
import subprocess
import threading
import wave
import zlib
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from video_forge.config import BACKEND_DIR
from video_forge import studio_render as render
from video_forge.studio_store import media, uid

RATE=48000
# Part of every effect's file name. Raise it when a sound changes, so films pick up the new one.
EDITION=1


# ---------------------------------------------------------------- building blocks

def clock(seconds):
    return np.arange(int(seconds*RATE))/RATE


def noise(seconds,rng):
    return rng.standard_normal(int(seconds*RATE))


def band(x,low,high,steep=2):
    """Keep the frequencies between low and high, with soft slopes that do not ring."""
    f=np.fft.rfftfreq(len(x),1/RATE)
    f[0]=1e-3
    gain=1/np.sqrt((1+(low/f)**(2*steep))*(1+(f/high)**(2*steep)))
    return np.fft.irfft(np.fft.rfft(x)*gain,len(x))


def glide(x,centre,width=.6):
    """Noise through a band that moves. centre(u) is its middle in Hz for u from 0 to 1, width is in octaves."""
    size,hop=1024,256
    window=np.hanning(size+1)[:-1]
    padded=np.concatenate([np.zeros(size),x,np.zeros(size)])
    out=np.zeros(len(padded))
    f=np.maximum(np.fft.rfftfreq(size,1/RATE),20)
    for at in range(0,len(padded)-size,hop):
        middle=centre(min(1,max(0,(at-size/2)/len(x))))
        gain=np.exp(-.5*(np.log2(f/middle)/width)**2)
        out[at:at+size]+=np.fft.irfft(np.fft.rfft(padded[at:at+size]*window)*gain,size)*window
    return out[size:size+len(x)]


def sweep(t,start,end,speed):
    """A sine whose pitch falls or rises from start to end."""
    return np.sin(2*np.pi*np.cumsum(end+(start-end)*np.exp(-t*speed))/RATE)


def ring(t,partials):
    """Struck material: (frequency, strength, seconds to fade) for every partial."""
    return sum(a*np.sin(2*np.pi*f*t)*np.exp(-t/d) for f,a,d in partials)


def swell(t,peak,rise=2,fall=2):
    """Smooth hump from zero to one to zero, with its top at `peak` of the length."""
    u=t/max(t[-1],1e-6)
    up=np.clip(u/peak,0,1)
    down=np.clip((1-u)/(1-peak),0,1)
    return np.sin(up*np.pi/2)**rise*np.sin(down*np.pi/2)**fall


def wander(t,rng,speed,low=0,high=1):
    """Slow random movement, for wind and fire."""
    points=rng.uniform(low,high,int(t[-1]*speed)+4)
    x=t*speed
    i=x.astype(int)
    u=(x-i)**2*(3-2*(x-i))
    return points[i]*(1-u)+points[i+1]*u


def put(out,at,x):
    i=int(at*RATE)
    n=min(len(x),len(out)-i)
    if n>0:
        # Struck sounds never quite reach zero. Cutting them there would click.
        end=np.minimum(1,np.arange(n,0,-1)/240)
        out[i:i+n]+=x[:n]*end


# ---------------------------------------------------------------- the effects

def whoosh(rng):
    t=clock(.75)
    return glide(noise(.75,rng),lambda u:350*2**(3*math.sin(math.pi*min(1,u*1.15))),.75)*swell(t,.48,2.4,2)


def soft_whoosh(rng):
    t=clock(1.2)
    return glide(noise(1.2,rng),lambda u:220*2**(1.8*math.sin(math.pi*u)),.8)*swell(t,.45,2,2.4)


def riser(rng):
    t=clock(2.4)
    air=glide(noise(2.4,rng),lambda u:300*2**(3.6*u),.6)
    tone=sum(np.sin(2*np.pi*np.cumsum(k*110*2**(1.6*(t/2.4)**1.5))/RATE)/k**1.6 for k in (1,2,3))
    return (air/air.std()+.5*tone)*swell(t,.94,2.6,1)


def impact(rng):
    t=clock(1.8)
    low=sweep(t,115,44,14)*np.exp(-t/.42)
    second=.45*sweep(t,230,88,14)*np.exp(-t/.2)
    crack=band(noise(1.8,rng),120,1400)*np.exp(-t/.05)
    return low+second+.5*crack/crack.std()*.25+.05*band(noise(1.8,rng),60,500)*np.exp(-t/.5)


def pop(rng):
    t=clock(.16)
    return np.sin(2*np.pi*np.cumsum(340+900*np.minimum(1,t/.05))/RATE)*np.exp(-t/.028)*np.minimum(1,t/.003)


def tick(rng):
    t=clock(.09)
    return ring(t,[(1900,1,.012),(3100,.6,.008),(5200,.25,.004)])+.12*band(noise(.09,rng),2000,9000)*np.exp(-t/.003)


def page_turn(rng):
    t=clock(.8)
    slide=glide(noise(.8,rng),lambda u:1500+2600*u,.8)
    flutter=.35+.65*wander(t,rng,38)**2
    body=slide/slide.std()*flutter*(.55*swell(np.minimum(t,.45),.5)+swell(np.maximum(t-.3,0),.45,1.6,2))
    flap=band(noise(.8,rng),150,900)
    return body+.5*flap/flap.std()*np.exp(-((t-.52)/.035)**2)


def pencil(rng):
    out=np.zeros(int(1.5*RATE))
    at=.02
    while at<1.35:
        length=rng.uniform(.07,.15)
        t=clock(length)
        middle=rng.uniform(2300,3800)
        stroke=glide(noise(length,rng),lambda u,m=middle:m*(1+.35*math.sin(math.pi*u)),.55)
        put(out,at,stroke/stroke.std()*swell(t,.4,1,1)*rng.uniform(.6,1)*(.75+.25*wander(t,rng,160)))
        at+=length+rng.uniform(.01,.05)
    return out


def footsteps(rng):
    out=np.zeros(int(2.3*RATE))
    for i in range(4):
        t=clock(.3)
        thud=sweep(t,150,82,40)*np.exp(-t/.045)
        body=band(noise(.3,rng),140,900)
        scuff=band(noise(.3,rng),900,4200)
        side=(1,.86)[i%2]
        put(out,.05+.52*i,side*(thud+.55*body/body.std()*np.exp(-t/.03)*.5+.16*scuff/scuff.std()*swell(t,.3,1,3)))
    return out


def fire(rng):
    t=clock(5)
    bed=band(noise(5,rng),70,420)
    hiss=band(noise(5,rng),900,5000)
    out=bed/bed.std()*(.35+.5*wander(t,rng,5))+.09*hiss/hiss.std()*wander(t,rng,7)
    at=0
    while at<4.8:
        length=rng.uniform(.004,.03)
        s=clock(.08)
        snap=band(noise(.08,rng),rng.uniform(700,1800),rng.uniform(3000,8000))
        put(out,at,snap/snap.std()*np.exp(-s/length)*rng.uniform(.25,1.5)**2)
        at+=rng.exponential(.075)
    return out*edges(t,.35,.8)


def wind(rng):
    t=clock(6)
    path=wander(t,rng,.9)
    low=glide(noise(6,rng),lambda u:260*2**(1.7*path[int(u*(len(path)-1))]),.45)
    high=glide(noise(6,rng),lambda u:900*2**(1.1*path[int(u*(len(path)-1))]),.35)
    return (low/low.std()+.22*high/high.std())*(.3+.9*path)*edges(t,1,1.4)


def water(rng):
    t=clock(5)
    bed=band(noise(5,rng),350,2400)
    out=.22*bed/bed.std()*(.7+.5*wander(t,rng,6))
    for _ in range(420):
        s=clock(rng.uniform(.03,.09))
        pitch=rng.uniform(420,1700)
        drop=np.sin(2*np.pi*np.cumsum(pitch*(1+.5*s/s[-1]))/RATE)*np.exp(-s/(.25*s[-1]))*np.minimum(1,s/.003)
        put(out,rng.uniform(0,4.9),drop*rng.uniform(.1,.8)**2)
    return out*edges(t,.4,.8)


def waves(rng):
    t=clock(7)
    out=np.zeros(len(t))
    for start,length in ((0,4.2),(2.9,4.1)):
        s=clock(length)
        foam=glide(noise(length,rng),lambda u:420*2**(1.9*math.sin(math.pi*min(1,u*1.3))),1.0)
        put(out,start,foam/foam.std()*swell(s,.38,2.2,2.2))
    return out*edges(t,.3,1)


def rain(rng):
    t=clock(5)
    bed=band(noise(5,rng),700,4200)
    out=.3*bed/bed.std()
    for _ in range(900):
        s=clock(.02)
        put(out,rng.uniform(0,4.95),np.sin(2*np.pi*rng.uniform(1000,3400)*s)*np.exp(-s/.003)*np.minimum(1,s/.0008)*rng.uniform(.1,1)**2)
    return out*edges(t,.6,1)


def thunder(rng):
    t=clock(4)
    low=band(noise(4,rng),38,190)
    crack=band(noise(4,rng),150,1500)
    roll=np.exp(-t/1.3)*(.35+wander(t,rng,7)**2)*np.minimum(1,t/.05)
    return low/low.std()*roll+.35*crack/crack.std()*np.exp(-t/.16)*(.4+wander(t,rng,40))*np.minimum(1,t/.02)


def crowd(rng):
    """People talking at a distance: many quiet voices, none of which can be understood."""
    t=clock(5)
    out=np.zeros(len(t))
    for _ in range(16):
        base=rng.uniform(95,235)
        pitch=base*(1+.16*(wander(t,rng,2.2)-.5))
        phase=np.cumsum(pitch)/RATE
        voice=sum(np.sin(2*np.pi*k*phase)/k for k in range(1,14))
        speaking=np.clip(wander(t,rng,rng.uniform(5,7.5))*1.7-.45,0,1)*np.clip(wander(t,rng,.8)*2.2-.5,0,1)
        first,second=rng.uniform(420,760),rng.uniform(1100,1900)
        out+=(band(voice,first*.8,first*1.25)+.4*band(voice,second*.85,second*1.2))*speaking*rng.uniform(.5,1)
    room=band(noise(5,rng),200,900)
    return (out/out.std()+.16*room/room.std())*edges(t,.6,1)


def bird(rng):
    out=np.zeros(int(1.9*RATE))
    for at,start,end,length in ((.05,3300,4300,.09),(.19,3300,4400,.09),(.34,4500,3000,.16),(.95,3500,4600,.08),(1.07,3500,4600,.08),
                                (1.19,3600,4700,.08),(1.33,4700,3100,.2)):
        t=clock(length)
        pitch=start+(end-start)*(t/length)+110*np.sin(2*np.pi*32*t)
        phase=np.cumsum(pitch)/RATE
        put(out,at,(np.sin(2*np.pi*phase)+.12*np.sin(4*np.pi*phase))*swell(t,.35,1.4,1.6)*rng.uniform(.75,1))
    return room(out,rng,.18,.1)


def heartbeat(rng):
    out=np.zeros(int(2.1*RATE))
    for beat in (.05,1.0):
        for at,pitch,size in ((0,62,1),(.29,76,.7)):
            t=clock(.3)
            # The second harmonic keeps it audible on phones, which play nothing at 60 Hz.
            put(out,beat+at,size*(sweep(t,pitch*1.5,pitch,30)+.5*sweep(t,pitch*3,pitch*2,30))*np.exp(-t/.07)*np.minimum(1,t/.006))
    return out


def drum(rng):
    t=clock(1.1)
    skin=band(noise(1.1,rng),200,2600)
    return sweep(t,190,84,26)*np.exp(-t/.24)+.4*sweep(t,300,151,26)*np.exp(-t/.13)+.22*skin/skin.std()*np.exp(-t/.018)


def bell(rng):
    t=clock(2.8)
    return ring(t,[(587,.7,1.1),(1174,1,.9),(1409,.45,.6),(1761,.4,.5),(2350,.35,.35),(3160,.2,.2)])*np.minimum(1,t/.002)


def coin(rng):
    out=np.zeros(int(1.0*RATE))
    for at,scale in ((.0,1),(.085,.75)):
        t=clock(.9)
        put(out,at,scale*ring(t,[(2093*(1+.335*(at>0)),1,.16),(4720,.4,.1),(6850,.2,.05)])*np.minimum(1,t/.001))
    return out


def typewriter(rng):
    out=np.zeros(int(1.6*RATE))
    at=.02
    for _ in range(9):
        t=clock(.09)
        click=band(noise(.09,rng),1100,6500)
        put(out,at,rng.uniform(.7,1)*(click/click.std()*np.exp(-t/.006)*.6+ring(t,[(rng.uniform(240,320),.8,.018),(1650,.3,.01)])))
        at+=rng.choice([.11,.14,.17,.24])
    return out


def camera(rng):
    out=np.zeros(int(.42*RATE))
    for at,size in ((.01,1),(.105,.75)):
        t=clock(.1)
        click=band(noise(.1,rng),900,7000)
        put(out,at,size*(click/click.std()*np.exp(-t/.007)*.6+ring(t,[(410,.6,.014),(2300,.35,.009)])))
    t=clock(.2)
    motor=band(noise(.2,rng),600,2600)
    put(out,.15,.12*motor/motor.std()*swell(t,.3,1,2))
    return out


def sparkle(rng):
    out=np.zeros(int(1.7*RATE))
    for i,note in enumerate((1568,1760,2093,2349,2637,3136,3520,4186)):
        t=clock(.8)
        put(out,.02+.075*i,(1-.06*i)*ring(t,[(note,1,.2),(note*2.76,.16,.07)])*np.minimum(1,t/.002))
    return room(out,rng,.25,.2)


def success(rng):
    out=np.zeros(int(1.3*RATE))
    for at,note in ((.0,523.25),(.13,659.25),(.26,783.99)):
        t=clock(1.0)
        put(out,at,ring(t,[(note,1,.26),(note*3.95,.18,.05),(note*2,.12,.15)])*np.minimum(1,t/.003))
    return out


def wrong(rng):
    out=np.zeros(int(.7*RATE))
    for at,note in ((.0,233),(.17,185)):
        t=clock(.45)
        put(out,at,ring(t,[(note,1,.12),(note*2,.35,.08),(note*3.02,.2,.05)])*np.minimum(1,t/.004))
    return out


def knock(rng):
    out=np.zeros(int(1.0*RATE))
    for i in range(3):
        t=clock(.25)
        tap=band(noise(.25,rng),250,1800)
        put(out,.03+.21*i,(1,.85,.95)[i]*(ring(t,[(176,1,.035),(320,.6,.025),(540,.3,.015)])+.25*tap/tap.std()*np.exp(-t/.008)))
    return out


def ticking(rng):
    out=np.zeros(int(4*RATE))
    for i in range(8):
        t=clock(.12)
        shift=(1,.82)[i%2]
        put(out,.03+.5*i,(1,.8)[i%2]*ring(t,[(1250*shift,1,.014),(2600*shift,.5,.009),(420*shift,.35,.02)]))
    return out


def edges(t,first,last):
    """Fade ambience in and out."""
    return np.clip(t/first,0,1)**1.5*np.clip((t[-1]-t)/last,0,1)**1.5


def room(x,rng,amount,length):
    """A little diffuse echo."""
    n=len(x)
    tail=rng.standard_normal(int(length*3*RATE))*np.exp(-np.arange(int(length*3*RATE))/(length*RATE))
    size=n+len(tail)
    wet=np.fft.irfft(np.fft.rfft(x,size)*np.fft.rfft(tail,size),size)[:n]
    return x+amount*wet*(x.std()/max(wet.std(),1e-9))


# name: maker, label, words that call for it. Order decides when two fit equally well.
LIBRARY={
    "thunder":(thunder,"Thunder",r"thunder\w*|lightning|storm(?:s|y)?"),
    "rain":(rain,"Rain",r"rain(?:s|ed|ing|y|fall)?|downpour|drizzl\w+"),
    "fire":(fire,"Fire crackle",r"(?:camp|bon)?fires?|flames?|burn(?:s|ed|ing|t)?|hearth|embers?|torch(?:es)?|cook(?:s|ed|ing)?|roast(?:s|ed|ing)?"),
    "waves":(waves,"Waves",r"waves|ocean|seas?|beach|shores?|sail(?:s|ed|ing|ors?)?|ships?|boats?"),
    "water":(water,"Running water",r"water|rivers?|streams?|lakes?|swim(?:s|ming)?|pour(?:s|ed|ing)?|fishing"),
    "wind":(wind,"Wind",r"wind(?:s|y)?|blizzard|deserts?|snow(?:s|y|storm)?|ice age|freez\w+|cold"),
    "crowd":(crowd,"Crowd murmur",r"crowds?|markets?|audiences?|villagers|people gather\w*|cit(?:y|ies)|parliament|everyone"),
    "bird":(bird,"Bird chirp",r"birds?|morning|dawn|sunrise|forests?|gardens?|spring"),
    "footsteps":(footsteps,"Footsteps",r"walk(?:s|ed|ing)?|footsteps?|march(?:es|ed|ing)?|migrat\w+|hik(?:e|es|ed|ing)|arriv(?:e|es|ed)|follow(?:s|ed)?"),
    "heartbeat":(heartbeat,"Heartbeat",r"heart(?:s|beats?)?|puls(?:e|es)|fear|afraid|scared|terrif\w+|nervous\w*"),
    "impact":(impact,"Impact",r"crash(?:es|ed)?|explo\w+|collapse[sd]?|fell|falls|extinct\w*|impact|asteroids?|smash\w*|collid\w+"),
    "drum":(drum,"Drum hit",r"drums?|battles?|wars?|army|armies|soldiers?|king|empires?"),
    "bell":(bell,"Bell",r"bells?|church(?:es)?|schools?|alarm|reminders?"),
    "coin":(coin,"Coin",r"coins?|money|gold|pa(?:y|ys|id)|dollars?|trad(?:e|es|ed|ing)|cheap|expensive|rich"),
    "typewriter":(typewriter,"Typewriter",r"typ(?:e|ed|es|ing|ewriters?)|reports?|newspapers?|letters?|keyboards?"),
    "camera":(camera,"Camera shutter",r"cameras?|photo(?:s|graph\w*)?|snapshots?|pictures? of"),
    "pencil":(pencil,"Pencil scribble",r"writ(?:e|es|ing|ten)|wrote|draw(?:s|n|ing|ings)?|drew|sketch\w*|notes?|sign(?:s|ed)|calculat\w+|scribbl\w+"),
    "page_turn":(page_turn,"Page turn",r"books?|pages?|chapters?|read(?:s|ing)?|librar(?:y|ies)|history|story|stories|scrolls?"),
    "ticking":(ticking,"Clock ticking",r"clocks?|ticking|minutes?|hours?|deadlines?|waiting|waited"),
    "knock":(knock,"Knock",r"knock(?:s|ed|ing)?|doors?|visitors?|neighbou?rs?"),
    "sparkle":(sparkle,"Sparkle",r"magic\w*|sparkl\w+|crystals?|stars?|discover(?:s|ed|y|ies)?|treasures?|wonder\w*"),
    "success":(success,"Success",r"success\w*|solved?|works|worked|won|wins?|victor(?:y|ies)|correct|finally|celebrat\w+"),
    "wrong":(wrong,"Wrong",r"wrong|mistakes?|fail(?:s|ed|ure)?|myths?|false|incorrect|never happened"),
    "riser":(riser,"Riser",r"suddenly|growing|grew|rises?|rising|rose|faster and faster|build(?:s|ing)? up|suspense"),
    "whoosh":(whoosh,"Whoosh",r"whoosh\w*|fast|quick(?:ly)?|r[au]n|runs|running|fl(?:y|ew|ies|ying)|thr(?:ow|ows|ew)|spears?|arrows?|rush\w*|swoosh\w*"),
    "soft_whoosh":(soft_whoosh,"Soft whoosh",r"soft whoosh|years? later|meanwhile|later|today|now imagine|travel\w*|transition"),
    "pop":(pop,"Pop",r"pops?|bubbles?|appears?|idea|suddenly there|question"),
    "tick":(tick,"Tick",r"tick|clicks?|counts?|steps?|lists?"),
}
WORDS={name:re.compile(rf"(?<!\w)(?:{words})(?!\w)",re.I) for name,(_,_,words) in LIBRARY.items()}
# How sure a word in each place makes us, and how loud each kind of effect may be under a voice.
AMBIENT={"fire":.22,"wind":.18,"water":.2,"waves":.2,"rain":.2,"crowd":.18,"ticking":.25,"thunder":.3}


@lru_cache(maxsize=None)
def samples(name):
    """The finished effect: mono, 48 kHz, no offset, no clicks, a common loudness and at most -3 dB peak."""
    if name not in LIBRARY:
        raise ValueError("Unknown sound. Choose one of: "+", ".join(LIBRARY))
    x=LIBRARY[name][0](np.random.default_rng(zlib.crc32(name.encode())))
    x=band(x,28,15000)
    x=x-x.mean()
    n=len(x)
    first,last=int(.002*RATE),int(min(.12*n,.06*RATE))
    x[:first]*=np.linspace(0,1,first)
    x[-last:]*=np.cos(np.linspace(0,np.pi/2,last))**2
    # Ears judge a click by a short moment and ambience by its average. The loudest 200 ms covers both.
    size=int(.2*RATE)
    power=np.cumsum(np.concatenate([[0],np.pad(band(x,120,9000),(0,max(0,size-n)))**2]))
    loud=math.sqrt(max((power[size:]-power[:-size]).max()/size,1e-12))
    return x*min(10**(-19/20)/loud,10**(-3/20)/np.abs(x).max())


def write_wav(path,x):
    """Save samples from -1 to 1, one or two channels, as 16 bit PCM."""
    x=np.atleast_2d(x)
    if x.shape[0]>2:
        x=x.T
    with wave.open(str(path),"wb") as out:
        out.setnchannels(x.shape[0])
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes((np.clip(x.T,-1,1)*32767).round().astype("<i2").tobytes())
    return path


def decode(path,filters=""):
    """Any recording as float samples, shape (2, n) at 48 kHz."""
    raw=render.run(*render.FFMPEG[:-1],"-i",str(path),*(("-af",filters) if filters else ()),
                   "-ac","2","-ar",str(RATE),"-f","f32le","-",timeout=600)
    return np.frombuffer(raw,"<f4").reshape(-1,2).T.copy()


def sounds():
    return [dict(name=name,label=label,seconds=round(len(samples(name))/RATE,2)) for name,(_,label,_) in LIBRARY.items()]


def make_sound(pid,name):
    """File a built-in effect in the project and return its asset key. Using it twice shares one file."""
    x=samples(name)
    key=hashlib.md5(f"videoforge sound {EDITION} {name}".encode()).hexdigest()+".wav"
    try:
        path=media(pid,key)
        if path.with_suffix(".json").is_file():
            return key
    except ValueError:
        pass
    with TemporaryDirectory() as tmp:
        file=write_wav(Path(tmp)/"sound.wav",x)
        return render.import_asset(pid,file,"audio",dict(provider="VideoForge",model="Built-in effects",name=name,label=LIBRARY[name][1],
                                   edition=EDITION,license="Made in code, free to use",cost_credits=0),key=key)


# ---------------------------------------------------------------- placing effects

def fitting(shot):
    """Effects this shot asks for as (score, name, word), best first."""
    found={}
    for text,score in ((shot.sound_note,3),(shot.line,2),(shot.prompt,1)):
        for i,(name,words) in enumerate(WORDS.items()):
            if name in found:
                continue
            hit=words.search(text)
            if not hit and score==3 and re.search(rf"\b{name.replace('_',' ')}\b",text,re.I):
                hit=re.search(rf"\b{name.replace('_',' ')}\b",text,re.I)
            if hit:
                # Earlier words matter more, and the order of the table settles the rest.
                found[name]=(score-hit.start()/2000-i/10000,name,hit[0] if score==2 else "")
    return sorted(found.values(),reverse=True)


def moment(pid,shot,word,length):
    """Start an effect on its word, when the narration has word times."""
    if not word or not shot.audio:
        return 0
    try:
        said=render.timed_words(pid,shot,shot.duration)
    except (ValueError,OSError,KeyError):
        return 0
    first=render.plain(word.split()[0])
    at=next((a for w,a,_ in said if render.plain(w)==first),0)
    return round(max(0,min(at-.05,shot.duration-min(length,.5))),2)


def pick(pid,shots,targets=()):
    """Choose effects as {shot id: [(name, start, gain)]}. Sparse, because effects tire quickly under a voice."""
    chosen={}
    names=[{x.name for x in s.sounds}|({"own"} if s.effect else set()) for s in shots]
    open_=[i for i,s in enumerate(shots) if not s.approved and not s.sounds and not s.effect and (not targets or s.id in targets)]
    options={i:fitting(shots[i]) for i in open_}
    # A note is a wish and is always met. The rest share what is left of one shot in three.
    room=math.ceil(len(shots)/3)-sum(bool(n) for n in names)
    order=sorted((i for i in open_ if options[i]),key=lambda i:(-math.floor(options[i][0][0]+.5),i))
    for i in order:
        wished=options[i][0][0]>2.5 or bool(targets)
        near=set().union(*(names[j] for j in (i-1,i+1) if 0<=j<len(shots)))
        if not wished and (room<=0 or near):
            continue
        free=[o for o in options[i] if o[1].replace("soft_","") not in {n.replace("soft_","") for n in near}]
        if not free:
            continue
        take=free[:1]
        if wished and len(free)>1 and free[1][0]>2.5 and (free[0][1] in AMBIENT)!=(free[1][1] in AMBIENT):
            # A place and an action together, such as wind and footsteps.
            take=free[:2]
        room-=1
        names[i]={name for _,name,_ in take}
        row=[]
        for _,name,word in take:
            size=len(samples(name))/RATE
            row.append((name,0 if name in AMBIENT else moment(pid,shots[i],word,size),AMBIENT.get(name,.32)))
        chosen[shots[i].id]=row
    return chosen


def place_sounds(run,cut,targets=()):
    """Fill Shot.sounds with fitting built-in effects. Shots that already have sounds keep them."""
    from video_forge.studio_store import Sound
    plan=pick(run.pid,cut.shots,set(targets or ()))
    keys={}
    for n,name in enumerate(dict.fromkeys(x[0] for row in plan.values() for x in row)):
        run.progress(90*n/max(1,len(plan)),f"Making the sound: {LIBRARY[name][1].lower()}")
        keys[name]=make_sound(run.pid,name)
    if not plan:
        return 0
    placed=[0]
    def fn(now):
        for shot in now.shots:
            if shot.id in plan and not shot.approved and not shot.sounds:
                shot.sounds=[Sound(asset=keys[name],at=at,gain=gain,name=name) for name,at,gain in plan[shot.id]]
                placed[0]+=1
    run.change(fn,"sounds")
    return placed[0]


# ---------------------------------------------------------------- music

MUSIC="ace_step_v1_5"
SEAM=4.0        # seconds over which the end of a loop melts into its beginning


def seam_length(n,seam=SEAM):
    return int(min(seam*RATE,n/5))


def loop(x,seam=SEAM):
    """Turn a piece into one that can be repeated without an audible join. x is (2, n).
    The end is blended into the beginning at the cut where both sound most alike, so the beat carries on."""
    n=x.shape[1]
    k=seam_length(n,seam)
    if k<RATE//10:
        return x
    mono=x.mean(0)
    head=mono[:k]
    # The end may be cut up to four seconds early to land on the same beat.
    reach=int(min(4*RATE,n/5))
    tail=mono[n-k-reach:]
    size=2**math.ceil(math.log2(len(tail)+k))
    match=np.fft.irfft(np.fft.rfft(tail,size)*np.conj(np.fft.rfft(head,size)),size)[:reach+1]
    power=np.cumsum(np.concatenate([[0],tail**2]))
    match=match/np.sqrt(np.maximum((power[k:k+reach+1]-power[:reach+1])*(head**2).sum(),1e-12))
    at=int(match.argmax())
    alike=float(np.clip(match[at],0,1))
    end=n-reach+at
    u=np.linspace(0,1,k)
    fall,rise=np.cos(u*np.pi/2),np.sin(u*np.pi/2)
    # Related signals add up louder than unrelated ones. This keeps the level steady in both cases.
    level=np.sqrt(fall**2+rise**2+2*fall*rise*alike)
    blend=(x[:,end-k:end]*fall+x[:,:k]*rise)/level
    return np.concatenate([x[:,k:end-k],blend],1)


def trimmed(x):
    """Drop silence and the fades that models like to put at both ends."""
    size=RATE//4
    n=x.shape[1]//size
    if n<12:
        return x
    level=np.sqrt((x[:,:n*size]**2).mean(0).reshape(n,size).mean(1))
    loud=np.flatnonzero(level>.35*np.median(level[level>0])) if level.any() else []
    if len(loud)<n/2:
        return x
    return x[:,loud[0]*size:(loud[-1]+1)*size]


def bed(path,seconds,target,looped=False):
    """Write music for the whole film. Short pieces repeat without an audible join."""
    wanted=int(round(seconds*RATE))
    x=decode(path,f"atrim=end={seconds+1:.3f}")
    if x.shape[1]<RATE//10:
        raise ValueError("The music file is empty")
    first=ready=x
    if x.shape[1]<wanted and not looped:
        opening=trimmed(x)
        ready=loop(opening)
        # The real opening plays once. The loop starts where its blend leads, right after those seconds.
        first=np.concatenate([opening[:,:seam_length(opening.shape[1])],ready],1)
    with wave.open(str(target),"wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(RATE)
        part=first
        while wanted>0:
            piece=part[:,:wanted]
            out.writeframesraw((np.clip(piece.T,-1,1)*32767).round().astype("<i2").tobytes())
            wanted-=piece.shape[1]
            part=ready
    return target


def music_prompt(cut,instruction=""):
    """Style text and tempo for a piece that stays out of the narrator's way."""
    mood=" ".join(instruction.split())
    given=re.search(r"(\d{2,3})\s*bpm",mood,re.I)
    words=(mood+" "+cut.style+" "+cut.title).lower()
    fast=re.search(r"\b(?:upbeat|energetic|playful|fun|fast|happy|quirky)\b",mood,re.I)
    slow=re.search(r"\b(?:calm|sad|slow|ambient|mysterious|dark|gentle|sleepy)\b",mood,re.I)
    bpm=min(180,max(50,int(given[1]))) if given else 108 if fast else 72 if slow else 88
    if not mood:
        mood="mysterious and thoughtful, gentle curiosity" if re.search(r"\b(?:dark|night|mystery|space|crime)\b",words) else \
             "warm, curious and lightly playful"
    return (f"instrumental background music for a narrated explainer video, {mood}, soft marimba, plucked strings, light bass and brushed "
            "percussion, simple repeating motif, steady and unobtrusive, leaves room for a speaking voice, clean mix, no vocals",bpm)


def music_task(cut,instruction="",seconds=None,seed=None):
    """The engine task. Kept apart from the run so it can be checked without the graphics card."""
    from video_forge.studio_models import BY_ID
    style,bpm=music_prompt(cut,instruction)
    total=seconds or sum(s.duration for s in cut.shots) or cut.target_seconds
    # Two seconds more than the film, because models end on a fade.
    length=int(min(BY_ID[MUSIC].max_seconds,max(20,math.ceil(total+4))))
    if seed is None:
        seed=zlib.crc32(f"{style}{cut.title}{cut.music}".encode())%2**31
    return dict(model_type=MUSIC,prompt="[Instrumental]",alt_prompt=style,audio_prompt_type="",duration_seconds=length,num_inference_steps=8,
                guidance_scale=1,scheduler_type="euler",custom_settings=dict(bpm=bpm),seed=seed,output_filename=uid())


def finish_music(pid,path,film,task,source=None):
    """Level a finished piece, make it loop when the film is longer, and file it."""
    from video_forge.studio_models import BY_ID
    x=trimmed(decode(path))
    if x.shape[1]<5*RATE or np.abs(x).max()<.003:
        raise ValueError("The music model returned silence. Try again with another description.")
    looped=x.shape[1]/RATE<film
    if looped:
        x=loop(x)
    x=x-x.mean(1,keepdims=True)
    x*=min(10**(-17/20)/math.sqrt((x**2).mean()),10**(-1.5/20)/np.abs(x).max())
    if not looped:
        x[:,:480]*=np.linspace(0,1,480)
    model=BY_ID[MUSIC]
    with TemporaryDirectory() as tmp:
        file=write_wav(Path(tmp)/"music.wav",x)
        return render.import_asset(pid,file,"audio",dict(provider="Wan2GP",model=MUSIC,name=model.name,license=model.license["name"],
            license_url=model.license["url"],prompt=task["alt_prompt"],bpm=task["custom_settings"]["bpm"],seed=task["seed"],
            settings=task,loop=looped,seconds=(source or {}).get("seconds"),cost_credits=0))


def finished_file(pid,key):
    """An engine result and its receipt. The unprocessed file is removed once the finished one is stored."""
    path=media(pid,key)
    return path,json.loads(path.with_suffix(".json").read_text(encoding="utf8"))["source"]


def forget(path):
    path.unlink(missing_ok=True)
    path.with_suffix(".json").unlink(missing_ok=True)


def make_music(run,cut,instruction=""):
    """Background music as long as the film. Longer films get a seamless loop."""
    from video_forge import studio_providers as providers
    task=music_task(cut,instruction)
    film=sum(s.duration for s in cut.shots) or cut.target_seconds
    made=[]
    run.progress(2,"Loading the music model")
    errors=providers.wan_batch(run.pid,[task],run.workdir(),
        lambda i,n,m:run.progress(5+85*n/max(1,m),f"Composing music · step {n}/{m}"),lambda i,key:made.append(key),run.poll)
    if not made:
        raise ValueError("No music was made. "+str(next(iter(errors.values()),"The engine returned no file"))[:200])
    run.progress(92,"Fitting the music to the film")
    path,source=finished_file(run.pid,made[0])
    key=finish_music(run.pid,path,film,task,source)
    before=cut.music
    def fn(now):
        # Music chosen while this was running stays.
        if now.music==before:
            now.music=key
    run.change(fn,"music")
    forget(path)
    return key


# ---------------------------------------------------------------- word times

@lru_cache(maxsize=1)
def voice_script():
    """The narration script runs in Kokoro's own Python, so its helpers are loaded from the file."""
    spec=importlib.util.spec_from_file_location("studio_voice",BACKEND_DIR/"scripts/studio_voice.py")
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def spoken_words(line,pronunciations):
    """Pairs of the written word and what is said for it."""
    said,origin=voice_script().respell(line,pronunciations)
    out=[]
    for match in re.finditer(r"\S+",line):
        inside=[c for c,o in enumerate(origin) if match.start()<=o<match.end()]
        out.append([match[0],said[inside[0]:inside[-1]+1].strip() if inside else match[0]])
    return out


class Aligner:
    """Finds when each word is spoken. One helper process on the processor serves a whole batch."""

    def __init__(self):
        from video_forge.services.wangp_service import get_wangp_service
        self.proc=None
        self.reason=""
        root=get_wangp_service().resolve_install_path()
        python=next((p for p in ([Path(root)/"env_venv/Scripts/python.exe",Path(root)/"env_venv/bin/python"] if root else []) if p.is_file()),None)
        weights=Path(root)/"ckpts/wav2vec" if root else None
        if not python or not (weights/"model.safetensors").is_file():
            self.reason="The word timing model is not installed"
            return
        self.proc=subprocess.Popen([str(python),str(BACKEND_DIR/"scripts/studio_align.py"),str(weights)],stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding="utf8",
                                   creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))

    def __enter__(self):
        return self

    def __exit__(self,*_):
        if self.proc:
            self.proc.kill()
            self.proc.communicate()

    def ask(self,path,words,timeout=240):
        """Returns {"words":[[start,end,score],...],"match":0..1,"heard":text}, or None when it cannot tell."""
        if not self.proc or self.proc.poll() is not None:
            self.reason=self.reason or "The word timing helper stopped"
            return None
        answer=[]
        def talk():
            try:
                self.proc.stdin.write(json.dumps(dict(file=str(path),words=words))+"\n")
                self.proc.stdin.flush()
                answer.append(self.proc.stdout.readline())
            except (OSError,ValueError):
                pass
        thread=threading.Thread(target=talk,daemon=True)
        thread.start()
        thread.join(timeout)
        try:
            row=json.loads(answer[0])
        except (IndexError,ValueError):
            self.reason="The word timing helper did not answer"
            self.proc.kill()
            return None
        if "error" in row:
            self.reason=row["error"]
            return None
        return row


def shares(words,seconds):
    """Word times by length alone, when nothing better is known."""
    weights=[len(w)+(4 if w[-1] in ".?!,;:" else 1) for w in words]
    out,t=[],0
    for word,weight in zip(words,weights):
        step=seconds*weight/sum(weights)
        out.append([word,round(t,3),round(t+step,3)])
        t+=step
    return out


def word_times(aligner,path,line,pronunciations,seconds):
    """Returns (words, how they were found, how well the recording matches the script or None)."""
    pairs=spoken_words(line,pronunciations)
    row=aligner.ask(path,[p[1] for p in pairs])
    if not row:
        return shares([p[0] for p in pairs],seconds),f"estimated from word length. {aligner.reason}",None
    out,last=[],0
    for (word,_),(start,end,_) in zip(pairs,row["words"]):
        start=min(max(start,last),seconds)
        last=min(max(end,start),seconds)
        out.append([word,round(start,3),round(last,3)])
    return out,"aligned with wav2vec2-base-960h",round(row["match"],3)


# ---------------------------------------------------------------- the second narrator

QWEN="qwen3_tts_customvoice"
SPEAKERS=("ryan","aiden")
GOOD=.8         # share of the script that has to be recognisable. 56 correct recordings scored .92 or more, wrong texts .40 or less


def speaker(voice):
    """am_ryan and am_aiden name the two English voices. Any Kokoro voice falls back to the calmer one."""
    name=voice.partition("_")[2].lower()
    return name if name in SPEAKERS else "aiden"


def voice_task(cut,shot,again=0):
    line=" ".join(shot.line.split())
    said=voice_script().respell(line,cut.pronunciations)[0]
    delivery=" ".join((shot.delivery or cut.delivery or "Calm, warm and clear, like a curious documentary narrator.").split())
    # The model stops by itself. The limit only ends a run that went astray.
    seconds=int(min(600,max(8,len(said.split())/1.4+6)))
    return dict(model_type=QWEN,prompt=said,alt_prompt=delivery,model_mode=speaker(cut.voice),audio_prompt_type="",duration_seconds=seconds,
                temperature=.9 if not again else .7,top_k=50,multi_prompts_gen_type="FG",num_inference_steps=0,video_length=0,
                seed=(shot.seed+1000003*again)%4294967295,output_filename=uid())


def tempo(speed):
    """atempo sounds best between .5 and 2, which covers everything the project allows."""
    return "" if abs(speed-1)<.005 else f"atempo={speed:.4f}"


def tidy(path,target,speed=1,filters=""):
    """Speed, no long silence at either end, and a click-free start. Returns the length in seconds."""
    x=decode(path,",".join(filter(None,[filters,tempo(speed)]))).mean(0)
    if not len(x) or np.abs(x).max()<.003:
        raise ValueError("The voice model returned silence")
    size=RATE//100
    n=len(x)//size
    level=np.sqrt((x[:n*size]**2).reshape(n,size).mean(1)) if n else np.array([1])
    loud=np.flatnonzero(level>max(.0025,.02*level.max()))
    start=max(0,loud[0]*size-int(.2*RATE))
    end=min(len(x),(loud[-1]+1)*size+int(.3*RATE))
    x=x[start:end].copy()
    x*=min(4,10**(-1.5/20)/np.abs(x).max(),10**(-20/20)/math.sqrt((x**2).mean()))
    fade=min(len(x)//2,240)
    x[:fade]*=np.linspace(0,1,fade)
    x[-fade:]*=np.linspace(1,0,fade)
    write_wav(target,x)
    return len(x)/RATE


def narrate_qwen(pid,cut,shots,work,on_voice=lambda shot,patch:None,poll=lambda:None):
    """Record the lines with Qwen3-TTS. Same results as studio_providers.narrate.
    Every recording is compared with its script. One that does not match is made again once."""
    from video_forge import studio_providers as providers
    if any(not s.line.strip() for s in shots):
        raise ValueError("Add narration to every selected shot first")
    work.mkdir(parents=True,exist_ok=True)
    patches,doubtful,problems={},{},{}
    def file(shot,path,seconds,words,method,match,task,tries):
        key=render.import_asset(pid,path,"audio",dict(provider="Qwen3-TTS",model=QWEN,voice=task["model_mode"],speed=cut.voice_speed,
            delivery=task["alt_prompt"],seed=task["seed"],settings=task,words=words,word_times=method,match=match,tries=tries,cost_credits=0))
        patches[shot.id]=dict(audio=key,duration=max(.1,seconds+shot.pause),audio_offset=0,audio_trimmed=False)
        on_voice(shot,patches[shot.id])
    with Aligner() as aligner:
        def attempt(group,again):
            tasks=[voice_task(cut,s,again) for s in group]
            def finished(i,key):
                raw,_=finished_file(pid,key)
                shot=group[i]
                target=work/f"{uid()}.wav"
                try:
                    seconds=tidy(raw,target,cut.voice_speed)
                except ValueError as exc:
                    problems[shot.id]=str(exc)
                    return
                finally:
                    forget(raw)
                words,method,match=word_times(aligner,target,shot.line,cut.pronunciations,seconds)
                result=(shot,target,seconds,words,method,match,tasks[i],again+1)
                old=doubtful.get(shot.id)
                if match is None or match>=GOOD:
                    doubtful.pop(shot.id,None)
                    file(*result)
                elif old is None or match>old[5]:
                    doubtful[shot.id]=result
            errors=providers.wan_batch(pid,tasks,work/f"try{again}",lambda i,n,m:poll(),finished,poll)
            problems.update({group[i].id:message for i,message in errors.items()})
        attempt(shots,0)
        again=[s for s in shots if s.id not in patches]
        if again and len(again)<=max(3,len(shots)*.5) or doubtful:
            try:
                attempt(again,1)
            except (ValueError,RuntimeError) as exc:
                # The first recordings are finished. An engine that stops now must not cost them.
                problems.update({s.id:str(exc) for s in again if s.id not in problems})
        # The better of two poor recordings is still more useful than none. qc() points it out.
        for result in list(doubtful.values()):
            file(*result)
    if len(patches)<len(shots):
        reason=next((problems[s.id] for s in shots if s.id not in patches and s.id in problems),"The engine returned no recording")
        raise ValueError(f"Qwen3 narration failed for {len(shots)-len(patches)} of {len(shots)} lines. {reason}"[:280])
    return patches


# ---------------------------------------------------------------- cleaning

# afftdn answers 25 ms late, which is measured and taken back here. Word times and captions depend on it.
CLEAN=(f"aresample={RATE},highpass=f=75:poles=2,apad=pad_len={RATE//40},afftdn=nr=11:nf=-42:tn=1,"
       f"atrim=start_sample={RATE//40},asetpts=PTS-STARTPTS")


def clean(path,target=None):
    """Remove rumble and steady noise from an imported recording. The length stays exactly the same."""
    path=Path(path)
    target=Path(target) if target else path.with_name(uid()+".wav")
    render.run(*render.FFMPEG,"-i",str(path),"-af",CLEAN,"-ar",str(RATE),"-c:a","pcm_s16le",str(target),timeout=600)
    return target
