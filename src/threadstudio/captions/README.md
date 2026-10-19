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

## Tests

```bash
pytest tests/test_captions_*.py
```
