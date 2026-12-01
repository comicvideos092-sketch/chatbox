"""Render an episode from a dated JSON script to a single MP4."""

import argparse
import io
import json
import math
import subprocess
import wave
from functools import lru_cache
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

import numpy as np
import onnxruntime as ort
from imageio_ffmpeg import get_ffmpeg_exe
from kokoro_onnx import Kokoro
from PIL import Image, ImageDraw, ImageFont, ImageOps

parser=argparse.ArgumentParser()
parser.add_argument("episode",type=Path)
parser.add_argument("output",type=Path)
args=parser.parse_args()
episode=json.loads(args.episode.read_text())
beats=episode["beats"]
if not 3 <= len(beats) <= 12 or not 1 <= len(episode["title"]) <= 90:
    raise ValueError("Provide 3–12 beats and a title up to 90 characters.")
for beat in beats:
    if not 1 <= len(beat["text"]) <= 135 or not 1 <= len(beat["speaker"]) <= 22:
        raise ValueError("Keep chat messages up to 135 characters and names up to 22.")

RATE, FPS = 24000,30
FFMPEG = get_ffmpeg_exe()
opts=ort.SessionOptions()
opts.intra_op_num_threads=4
opts.inter_op_num_threads=1
tts=Kokoro.from_session(ort.InferenceSession("models/kokoro-v1.0.int8.onnx",sess_options=opts),
                        "models/voices-v1.0.bin")
voice_choices={"af_heart","af_bella","af_nicole","am_michael","am_adam","am_fenrir"}
prosody={"emphasis":(1.065,.6),"bright":(1.075,1.6),"surprise":(1.03,2.4),"dry":(.97,-.5)}
scenes=[]
for i, beat in enumerate(beats):
    effect=beat.get("effect","")
    if effect=="ring":
        samples=np.empty(0)
    else:
        voice=beat.get("voice")
        if voice not in voice_choices:
            raise ValueError(f"Unsupported voice at line {i+1}.")
        speed,pitch=prosody.get(effect,(1.045,0))
        samples,_=tts.create(beat.get("spoken",beat["text"]),voice=voice,speed=speed,lang="en-us")
        active=np.flatnonzero(np.abs(samples)>.005)
        samples=samples[max(0,active[0]-700):active[-1]+1000]
        chain=f"rubberband=pitch={2**(pitch/12)}:pitchq=quality:formant=preserved,highpass=f=70"
        audio=subprocess.run([FFMPEG,"-v","error","-f","f32le","-ac","1","-ar",str(RATE),
                              "-i","pipe:0","-af",chain,"-f","f32le","pipe:1"],
                             input=samples.astype("<f4").tobytes(),capture_output=True,check=True)
        samples=np.frombuffer(audio.stdout,dtype="<f4").copy()
        samples[:100]*=np.linspace(0,1,100)
        samples[-200:]*=np.linspace(1,0,200)
        rms=max(.01,float(np.sqrt(np.mean(samples**2))))
        samples=np.tanh(samples*(.105/rms))
    scenes.append((beat,samples))

W,H=720,1280
TOP,BOTTOM=172,1058
LEFT,RIGHT=53,642
BG,WHITE,MUTED="#050506","#f5f5f9","#a7a9b7"

@lru_cache
def font(size,bold=False):
    return ImageFont.truetype("fonts/DejaVuSans"+("-Bold" if bold else "")+".ttf",size)

def label(draw,x,y,message,size=34,fill=WHITE,bold=False,anchor="lt"):
    draw.text((x,y),message,font=font(size,bold),fill=fill,anchor=anchor)

def wrap(message,size,maximum):
    rows=[""]
    for word in message.split():
        if font(size).getlength(word)>maximum:
            raise ValueError(f"An unbroken word exceeds the message width: {word}")
        candidate=(rows[-1]+" "+word).strip()
        if rows[-1] and font(size).getlength(candidate)>maximum:
            rows.append(word)
        else:
            rows[-1]=candidate
    return rows

@lru_cache
def photo_asset(url):
    allowed={"upload.wikimedia.org","www.publicdomainpictures.net"}
    address=urlsplit(url)
    if address.scheme!="https" or address.hostname not in allowed or address.username or address.port:
        raise ValueError("Photo URLs must use a supported public image host.")
    request=Request(url,headers={"User-Agent":"ChatStoriesVideoRenderer/1.0 (public licensed image attribution)"})
    with urlopen(request,timeout=20) as response:
        result=urlsplit(response.url)
        if result.scheme!="https" or result.hostname not in allowed:
            raise ValueError("Photo redirected to an unsupported host.")
        data=response.read(6_000_001)
    if len(data)>6_000_000:
        raise ValueError("Photo exceeds 6 MB.")
    with Image.open(io.BytesIO(data)) as image:
        if image.format not in ("JPEG","PNG","WEBP") or image.width*image.height>25_000_000:
            raise ValueError("Unexpected photo format or size.")
        return ImageOps.fit(image.convert("RGB"),(204,153),Image.Resampling.LANCZOS,centering=(.5,.49))

photo_mask=Image.new("L",(204,153))
ImageDraw.Draw(photo_mask).rounded_rectangle((0,0,203,152),14,fill=255)
palette=("#efaa93","#a9a5fa","#99d8b4","#ffc674")
senders=list(dict.fromkeys(beat["speaker"] for beat in beats if not beat.get("outgoing")))

def picture_for(spec):
    if not spec:
        return None
    if spec.get("file") == "assets/birthday-cake.jpg":
        with Image.open(spec["file"]) as image:
            return image.convert("RGB")
    try:
        return photo_asset(spec["url"])
    except URLError:
        print("Optional photo is unavailable from the image host.",flush=True)
        return None

def message_card(beat):
    sender,message=beat["speaker"],beat["text"]
    if beat.get("effect")=="ring":
        card=Image.new("RGB",(W,84),BG)
        draw=ImageDraw.Draw(card)
        draw.rounded_rectangle((106,11,608,73),27,fill="#20161e",outline="#38242d",width=2)
        label(draw,357,32,f"{sender}  ·  {message}",22,"#f5b1b4",anchor="mt")
        return card
    mine=beat.get("outgoing",False)
    rows=wrap(message,36,474 if mine else 534)
    picture=picture_for(beat.get("photo")) if not mine else None
    height=42*len(rows)+(45 if mine else 39)+(184 if picture is not None else 0)
    card=Image.new("RGB",(W,height),BG)
    draw=ImageDraw.Draw(card)
    if mine:
        width=max(112,math.ceil(max(font(36).getlength(s) for s in rows))+48)
        x=RIGHT-width
        draw.rounded_rectangle((x,2,RIGHT,height-13),25,fill="#272586")
        for i,row in enumerate(rows):
            label(draw,x+24,20+i*42,row,36)
    else:
        label(draw,LEFT,1,sender,20,palette[senders.index(sender)%len(palette)],bold=True)
        for i,row in enumerate(rows):
            label(draw,LEFT,32+i*42,row,36)
        if picture is not None:
            photo=beat["photo"]
            y=height-183
            card.paste(picture,(LEFT,y),photo_mask)
            label(draw,LEFT,y+160,photo["credit"][:90],13,MUTED)
    return card

cards=[message_card(beat) for beat in beats]
positions=[]
cursor=TOP+69
for card in cards:
    positions.append(cursor)
    cursor+=card.height+22

def scroll_for(index):
    return max(0,positions[index]+cards[index].height+30-BOTTOM) if index>=0 else 0

screen=Image.new("RGB",(W,H),BG)
draw=ImageDraw.Draw(screen)
draw.rectangle((0,0,W,TOP-1),fill="#0d0e12")
draw.line((0,TOP-1,W,TOP-1),fill="#242630",width=1)
draw.line((67,103,51,119,67,135),fill="#a1a7ff",width=4)
draw.ellipse((91,88,151,148),fill="#302d5c")
label(draw,121,118,episode["chat"][:1].upper(),31,"#dfdcff",True,"mm")
label(draw,170,92,episode["chat"][:24],32,WHITE,True)
label(draw,170,129,episode.get("subtitle","Chat Stories")[:48],20,MUTED)
for i in range(3):
    x=616+10*i
    draw.ellipse((x,116,x+4,120),fill=MUTED)
draw.line((0,1081,W,1081),fill="#191a20",width=1)
draw.rounded_rectangle((48,1111,648,1173),30,fill="#101117",outline="#292a34",width=1)
label(draw,79,1128,"Message",26,MUTED)
draw.line((599,1130,613,1142,599,1155),fill="#797ca3",width=3)

segments=[]
frames=0
for i,(beat,voice) in enumerate(scenes):
    lead=.2
    tail=1.38 if i==len(scenes)-1 else .37
    duration=1.40 if beat.get("effect")=="ring" else lead+len(voice)/RATE+tail
    length=math.ceil(duration*FPS)
    segments.append((frames,length,voice,lead))
    frames+=length

def render(i,local):
    frame=screen.copy()
    thread=Image.new("RGB",(W,BOTTOM-TOP),BG)
    old,new=scroll_for(i-1),scroll_for(i)
    ease=1-(1-min(1,local/(.26*FPS)))**3
    scroll=round(old+(new-old)*ease)
    for j,card in enumerate(cards[:i+1]):
        y=positions[j]-scroll-TOP
        if j==i:
            y+=round(10*(1-ease))
        if y<thread.height and y+card.height>0:
            thread.paste(card,(0,y))
    frame.paste(thread,(0,TOP))
    return frame

def sound(duration,freq,gain,decay):
    t=np.arange(round(RATE*duration))/RATE
    curve=np.minimum(1,450*t)*np.minimum(1,240*(duration-t))*np.exp(-decay*t)
    return gain*(np.sin(2*np.pi*freq*t)+.14*np.sin(4*np.pi*freq*t))*curve

waveform=np.zeros(frames*RATE//FPS)
def add(time,samples):
    start=round(time*RATE)
    length=min(len(samples),len(waveform)-start)
    waveform[start:start+length]+=samples[:length]

for i,(start,length,voice,lead) in enumerate(segments):
    time=start/FPS
    if beats[i].get("effect")=="ring":
        for offset in [.04,.30,.66,.92]:
            add(time+offset,sound(.18,660,.070,1.5)+sound(.18,880,.035,1.5))
    else:
        add(time,sound(.145,605 if beats[i].get("outgoing") else 835,.043,25))
        add(time+lead,voice)
audio_path=args.output.with_suffix(".wav")
args.output.parent.mkdir(parents=True,exist_ok=True)
with wave.open(str(audio_path),"wb") as mix:
    mix.setparams((1,2,RATE,0,"NONE","not compressed"))
    mix.writeframes((np.clip(waveform,-1,1)*32767).astype("<i2").tobytes())

cmd=[FFMPEG,"-loglevel","error","-y","-f","rawvideo","-pix_fmt","rgb24","-s",f"{W}x{H}",
     "-r",str(FPS),"-i","pipe:0","-i",str(audio_path),"-vf","scale=1080:1920:flags=lanczos",
     "-af","loudnorm=I=-16:TP=-1.5:LRA=9","-c:v","libx264","-threads","6","-preset","fast","-crf","19",
     "-pix_fmt","yuv420p","-ar","48000","-c:a","aac","-b:a","160k","-movflags","+faststart",str(args.output)]
with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
    for i,(_,length,_,_) in enumerate(segments):
        for j in range(length):
            proc.stdin.write(render(i,j).tobytes())
    proc.stdin.close()
    if proc.wait():
        raise SystemExit("Video encoding failed.")
audio_path.unlink()
print(f"Rendered {frames/FPS:.1f}s, 1080×1920, H.264 and AAC.")
