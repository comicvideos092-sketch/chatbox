import sys
from pathlib import Path
import json, wave
import numpy as np
import onnxruntime as ort
from kokoro_onnx import Kokoro

folder = Path(sys.argv[2])
folder.mkdir(parents=True, exist_ok=True)
story = json.loads(Path(sys.argv[1]).read_text())["beats"]
if not 3 <= len(story) <= 12:
    raise ValueError("Provide 3–12 messages.")
opts = ort.SessionOptions()
opts.intra_op_num_threads = 4
opts.inter_op_num_threads = 1
session = ort.InferenceSession(str(Path("models/kokoro-v1.0.int8.onnx")), sess_options=opts)
tts = Kokoro.from_session(session, str(Path("models/voices-v1.0.bin")))
rate = 24000
clips = []
for row in story:
    speed = {"surprise": 1.02, "dry": .95, "emphasis": 1.06}.get(row.get("effect"), 1.01)
    clip, sr = tts.create(row["text"], voice=row["voice"], speed=speed, lang="en-us")
    assert sr == rate
    live = np.flatnonzero(abs(clip)>.005)
    clip = clip[max(0, live[0]-400):live[-1]+750]
    clip = np.tanh(clip*min(2.3,.12/max(.01,np.sqrt(np.mean(clip**2)))))
    clip[:100] *= np.linspace(0,1,100)
    clip[-160:] *= np.linspace(1,0,160)
    clips.append(clip)

mix = np.zeros(30*rate)
gaps = [.42]*(len(story)-1)
gaps[-1] = .82
photo = Path(sys.argv[1]).with_suffix(".jpg")
photo_after = json.loads(Path(sys.argv[1]).read_text()).get("photo_after")
if photo.is_file() and (type(photo_after) is not int or not 0 <= photo_after < len(story)):
    raise ValueError("A photo requires a valid zero-based photo_after index.")
if photo.is_file() and photo_after < len(gaps):
    gaps[photo_after] = 1.7
total_voice = sum(len(c)/rate for c in clips)
scale = (28.75-.18-.10*len(story)-total_voice)/sum(gaps)
assert scale >= .25, scale
clock = .18

def put(at,waveform):
    start = round(at*rate)
    end = min(len(mix),start+len(waveform))
    mix[start:end] += waveform[:end-start]

def ping(freq, length, strength):
    t=np.arange(int(rate*length))/rate
    return strength*np.sin(2*np.pi*freq*t)*np.minimum(1,500*t)*np.exp(-18*t)

for i,(row,clip) in enumerate(zip(story,clips)):
    row["start"] = round(clock,4)
    put(clock,ping(570 if row.get("outgoing") else 790,.14,.029))
    put(clock+.10,clip)
    clock += .10+len(clip)/rate
    row["end"] = round(clock,4)
    if i < len(gaps):
        clock += scale*gaps[i]
photo_start = None
if photo.is_file():
    photo_start = story[photo_after]["end"]+.12
    put(photo_start, ping(1030,.18,.035)+ping(1280,.18,.028))
with wave.open(str(folder/"mix.wav"),"wb") as out:
    out.setparams((1,2,rate,0,"NONE","not compressed"))
    out.writeframes((mix.clip(-1,1)*32767).astype("<i2").tobytes())
print([(r["start"],r["end"]) for r in story], photo_start)
(folder/"timing.json").write_text(json.dumps({"story":story,"photo_start":photo_start}))
