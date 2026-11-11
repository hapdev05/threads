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

## Caption analytics

Run a read-only check on an SRT, WebVTT or caption JSON file. Use
`validate` when you need individual cue numbers and messages.

```bash
python -m threadstudio.captions analyze episode.srt
python -m threadstudio.captions analyze episode.vtt --format json -o stats.json
python -m threadstudio.captions analyze episode.srt --format csv -o stats.csv
```

Without `-o`, the report goes to stdout. Use a separate output path.
A successful report exits with 0 even when cues have issues. Input and
output errors return 2. Existing report files are replaced.

```python
from threadstudio.captions import load
from threadstudio.captions.analytics import analyze
from threadstudio.captions.validate import Rules

stats = analyze(load("episode.srt"), Rules(max_cps=20))
print(stats.flagged_count, stats.quality_percent)
```

- Quality is the percentage of cues that pass all validation rules in input
  order. A cue with several issues counts once. Repeated text and gaps are
  descriptive metrics and do not lower this percentage.
- Durations sum each cue separately, including overlaps. Gaps are counted
  between covered intervals, ignoring zero-length cues and leading or trailing
  silence. All time measurements use milliseconds.
- Words are whitespace-separated tokens. Characters include spaces but omit
  line feeds. Mean CPS averages the speeds of positive-duration cues. Text
  with zero duration still triggers the fast-reading rule.
- Duplicate count includes each nonempty repetition after the first anywhere
  in the track, ignoring case, spacing and Unicode composition.
- Undefined means and percentages appear as `n/a` in text, `null` in JSON,
  and empty cells in CSV. CSV has a header followed by one summary row.
