# Changelog: threadstudio.captions

## 0.4.0 (2026-11-10)

- Platform style presets (`tiktok`, `shorts`, `reels`, `threads`, `landscape`)
  and `convert --preset/--karaoke`.
- Build cues straight from TTS clips: `Segment`, `cues_from_segments`,
  JSON manifests with `.wav` durations, and the `align` CLI command.

## 0.3.0 (2026-10-19)

- SRT/VTT/JSON readers; SRT/VTT/JSON/ASS writers.
- Timing transforms, text normalisation, reading-speed validator.
- Karaoke word timings, ffmpeg burn-in commands, batch conversion and CLI.
