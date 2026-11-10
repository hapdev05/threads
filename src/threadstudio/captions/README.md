# threadstudio.captions

Small, dependency-free subtitle toolkit used by the video pipeline.

## Features

| Area | Module | What it does |
| --- | --- | --- |
| Model | `cue.py`, `timecode.py` | `Cue` dataclass (ms timings) and SRT/VTT timestamp helpers |
| Formats | `srt.py`, `vtt.py`, `jsonio.py`, `ass.py` | Read SRT/VTT/JSON, write SRT/VTT/JSON/ASS |
| Timing | `timing.py` | shift, scale, clamp, merge short cues, split long cues, fix overlaps |
| Text | `text.py` | display width (CJK/Vietnamese aware), balanced wrapping, tag/emoji cleanup |
| QA | `validate.py` | reading speed (CPS), duration, line count/width, overlaps |
| Karaoke | `karaoke.py` | word timings from text or TTS durations, `\k` ASS tags |
| Rendering | `ffmpeg.py` | burn-in commands for libx264 or NVENC |
| Batch | `batch.py` | convert whole folders in parallel |
| Presets | `presets.py` | TikTok / Shorts / Reels / Threads / landscape ASS styles |
| TTS align | `align.py` | build cues from TTS clips (.wav durations or JSON manifest) |

## Python

```python
from threadstudio.captions import load, save
from threadstudio.captions.timing import fix_overlaps, merge_short
from threadstudio.captions.ass import AssStyle

cues = merge_short(fix_overlaps(load("episode.srt")))
save(cues, "episode.ass", style=AssStyle(font="Be Vietnam Pro", size=72), karaoke=True)
```

## CLI

```bash
python -m threadstudio.captions convert in.srt out.vtt
python -m threadstudio.captions shift in.srt --ms -350 -o fixed.srt
python -m threadstudio.captions validate in.srt --max-cps 20
python -m threadstudio.captions batch subs/ out/ --to ass
python -m threadstudio.captions burn video.mp4 out/ep1.ass final.mp4 --encoder h264_nvenc
```

`validate` exits with code 1 when issues are found, so it can gate CI.

## Platform presets

`--preset` picks a ready-made ASS style and canvas size:
`tiktok`, `shorts`, `reels`, `threads`, `landscape`.

```bash
python -m threadstudio.captions convert ep1.srt ep1.ass --preset tiktok --karaoke
```

## Captions from TTS audio

Describe the voice-over clips in a JSON manifest (paths relative to the manifest):

```json
[
  {"text": "Xin chào mọi người", "audio": "clips/001.wav", "speaker": "an"},
  {"text": "Hôm nay mình kể chuyện này", "duration_ms": 1800, "pause_after_ms": 400}
]
```

```bash
python -m threadstudio.captions align manifest.json ep1.srt --pause 250
```

## Tests

```bash
pytest tests/test_captions_*.py
```
