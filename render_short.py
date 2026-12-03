from functools import lru_cache
from pathlib import Path
import json, math, subprocess, sys
from imageio_ffmpeg import get_ffmpeg_exe
from PIL import Image, ImageDraw, ImageFont, ImageOps

episode_path=Path(sys.argv[1])
p=Path(sys.argv[2])
episode=json.loads(episode_path.read_text())
data=json.loads((p/"timing.json").read_text())
story=data["story"]
photo_start=data["photo_start"]
width,height,fps=720,1280,30
regular="fonts/DejaVuSans.ttf"
bold="fonts/DejaVuSans-Bold.ttf"

@lru_cache(None)
def font(size,heavy=False):
    return ImageFont.truetype(bold if heavy else regular,size)

def label(draw,xy,text,size,color,heavy=False,anchor=None):
    draw.text(xy,text,font=font(size,heavy),fill=color,anchor=anchor)

def wrap(text,face,maximum):
    result=[]
    line=""
    for word in text.split():
        candidate=(line+" "+word).strip()
        if line and face.getlength(candidate)>maximum:
            result.append(line)
            line=word
        else:
            line=candidate
    return result+[line]

def make_message(row,index):
    own=row.get("outgoing")
    name=row["speaker"]
    lines=wrap(row["text"],font(31,True),464)
    message_width=int(max(font(31,True).getlength(line) for line in lines))+39
    x=611-message_width if own else 52
    box_height=28+38*len(lines)
    bubble=Image.new("RGBA",(width,box_height+43))
    d=ImageDraw.Draw(bubble)
    special=index==len(story)-2
    background="#f0bf96" if special else "#bde7d5" if own else "#252d38"
    foreground="#1b2527" if own or special else "#f2f4f8"
    label(d,(x+8 if not own else x+message_width-8,1),name.upper(),15,
          "#fab68c" if name=="Mom" else "#aee0cd" if own else "#d6b5fc",True,"ra" if own else "la")
    d.rounded_rectangle((x,25,x+message_width,box_height+25),22,fill=background)
    if own:
        d.rounded_rectangle((x+message_width-22,box_height+5,x+message_width,box_height+25),4,fill=background)
    else:
        d.rounded_rectangle((x,box_height+5,x+20,box_height+25),4,fill=background)
    for i,line in enumerate(lines):
        label(d,(x+19,35+38*i),line,31,foreground,True)
    if i>2: raise RuntimeError("Message too tall")
    return bubble

def make_photo():
    shot=Image.open(episode_path.with_suffix(".jpg")).convert("RGB")
    shot=ImageOps.fit(shot,(468,341),method=Image.Resampling.LANCZOS,centering=(.5,.43))
    card=Image.new("RGBA",(width,409))
    plate=Image.new("RGB",(468,388),"#292f38")
    plate.paste(shot,(0,0))
    draw=ImageDraw.Draw(plate)
    label(draw,(16,354),episode.get("photo_caption", "Photo")[:34],21,"#f4f2f1",True)
    mask=Image.new("L",plate.size)
    ImageDraw.Draw(mask).rounded_rectangle((0,0,467,387),22,fill=255)
    card.paste(plate,(52,0),mask)
    return card

def make_emoji():
    render=Image.new("RGBA",(74,74))
    d=ImageDraw.Draw(render)
    d.ellipse((5,6,69,70),fill="#151c25",outline="#ffdcad",width=2)
    d.ellipse((16,17,57,58),fill="#ffd268")
    d.arc((23,28,34,38),180,350,fill="#3a2832",width=3)
    d.arc((39,28,50,38),185,355,fill="#3a2832",width=3)
    d.pieslice((27,34,46,50),0,180,fill="#5a3034")
    d.ellipse((17,38,24,47),fill="#83dbff")
    d.ellipse((49,38,56,47),fill="#83dbff")
    return render

base=Image.new("RGB",(width,height),"#111620")
draw=ImageDraw.Draw(base)
for y in range(height):
    t=abs(y-528)/752
    draw.line((0,y,width,y),fill=(round(18-4*t),round(24-4*t),round(35-5*t)))
draw.rounded_rectangle((28,129,669,1111),radius=30,fill="#131923",outline="#36414f",width=2)
draw.rounded_rectangle((29,130,668,235),radius=29,fill="#222b38")
draw.rectangle((29,202,668,235),fill="#222b38")
draw.ellipse((53,152,112,211),fill="#bde7d5")
label(draw,(82,183),episode["chat"][0].upper(),30,"#1f3331",True,"mm")
label(draw,(130,155),episode["chat"][:26],32,"#f0f5f8",True)
label(draw,(132,195),", ".join(dict.fromkeys(row["speaker"] for row in story))[:32],19,"#aebdcb")
draw.rounded_rectangle((50,1048,645,1087),radius=15,fill="#1c2530",outline="#34414e")
label(draw,(68,1057),"Message",17,"#788899")
draw.polygon([(607,1061),(628,1068),(607,1076),(612,1068)],fill="#a9cdbf")
draw.line((54,1134,641,1134),fill="#333f4c",width=2)
label(draw,(55,1159),"CHAT STORIES",15,"#a5b1bc",True)

cards=[(0 if i==0 else row["start"],make_message(row,i),False) for i,row in enumerate(story)]
joined=Image.new("RGBA",(width,55))
jd=ImageDraw.Draw(joined)
if episode.get("join_notice"):
    label(jd,(346,18),episode["join_notice"][:45],18,"#aebdcb",True,"mm")
    cards.insert(1,(story[0]["end"]+.1,joined,False))
if photo_start is not None:
    cards.append((photo_start,make_photo(),True))
cards.sort(key=lambda card:card[0])
emoji=make_emoji()
top=257
viewport_height=763

def frame_image(t):
    frame=base.copy()
    active=[card for card in cards if card[0]<=t]
    total=sum(c[1].height for c in active)
    latest=active[-1]
    overflow=max(0,total-viewport_height)
    prior=max(0,total-latest[1].height-viewport_height)
    ease=1-(1-min(1,(t-latest[0])/.27))**3
    y=round(0-(prior+(overflow-prior)*ease))
    viewport=Image.new("RGB",(width,viewport_height),"#131923")
    for start,card,photograph in active:
        elapsed=t-start
        offset=round(11*(1-min(1,elapsed/.17))**2) if start else 0
        fill=card if not offset else card.copy()
        if offset:
            fill.putalpha(fill.getchannel("A").point(lambda a:round(a*(1-offset/15))))
        viewport.paste(fill,(0,y+offset),fill)
        if photograph and .36<=elapsed<=2.2:
            phase=elapsed-.36
            rise=min(1,phase/.16)
            ey=round(y+16+20*(1-rise)-6*math.sin(phase*6)*math.exp(-phase*1.5))
            e=emoji
            if phase<.16 or elapsed>1.95:
                e=emoji.copy()
                strength=rise if phase<.16 else max(0,(2.2-elapsed)/.25)
                e.putalpha(e.getchannel("A").point(lambda a:round(a*strength)))
            viewport.paste(e,(479,ey),e)
        y+=card.height
    frame.paste(viewport.crop((29,0,668,viewport_height)),(29,top))
    d=ImageDraw.Draw(frame)
    d.line((54,1134,54+round(587*t/30),1134),fill="#aee3cf",width=2)
    return frame

out=p/"episode.mp4"
cmd=[get_ffmpeg_exe(),"-v","error","-y","-f","rawvideo","-pix_fmt","rgb24","-s",f"{width}x{height}",
     "-r",str(fps),"-i","pipe:0","-i",str(p/"mix.wav"),"-vf","scale=1080:1920:flags=lanczos",
     "-af","loudnorm=I=-16:TP=-1.5:LRA=9","-c:v","libx264","-preset","fast","-crf","17","-threads","6",
     "-pix_fmt","yuv420p","-c:a","aac","-ar","48000","-b:a","160k","-t","30","-movflags","+faststart",str(out)]
with subprocess.Popen(cmd,stdin=subprocess.PIPE) as process:
    for i in range(900):
        frame=frame_image(i/fps)
        process.stdin.write(frame.tobytes())
    process.stdin.close()
    if process.wait() != 0:
        raise RuntimeError("Video encoding failed")
print(out)
