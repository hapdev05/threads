import pytest

from threadstudio.captions.align import Segment, cues_from_segments


def test_cues_follow_audio_durations():
    segments = [
        Segment("Xin chào", 1200, "an", pause_after_ms=0),
        Segment("  ", 300),
        Segment("Bạn khỏe không?", 900),
    ]
    cues = cues_from_segments(segments, start_ms=500)
    assert [(c.start, c.end, c.text) for c in cues] == [
        (500, 1700, "Xin chào"),
        (2250, 3150, "Bạn khỏe không?"),
    ]
    assert cues[0].meta == {"speaker": "an"}
    assert cues[1].index == 2


def test_long_segment_is_split():
    cues = cues_from_segments([Segment(" ".join(["từ"] * 60), 6000)], max_chars=40)
    assert len(cues) > 1
    assert cues[-1].end == 6000


def test_negative_duration():
    with pytest.raises(ValueError):
        cues_from_segments([Segment("x", -1)])


import json
import wave

from threadstudio.captions import load
from threadstudio.captions.align import segments_from_manifest
from threadstudio.captions.cli import main


def _wav(path, ms, rate=16000):
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x00\x00" * (rate * ms // 1000))


def test_manifest_with_wav(tmp_path):
    _wav(tmp_path / "a.wav", 500)
    segments = segments_from_manifest(
        [
            {"text": "một", "audio": "a.wav", "speaker": "an"},
            {"text": "hai", "duration_ms": 700, "pause_after_ms": 100},
        ],
        tmp_path,
    )
    assert [s.duration_ms for s in segments] == [500, 700]
    assert segments[0].speaker == "an" and segments[1].pause_after_ms == 100
    with pytest.raises(ValueError):
        segments_from_manifest([{"text": "x"}])
    with pytest.raises(ValueError):
        segments_from_manifest([{"text": "x", "audio": "a.mp3"}], tmp_path)


def test_cli_align(tmp_path, capsys):
    _wav(tmp_path / "a.wav", 800)
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps([{"text": "xin chào", "audio": "a.wav"}]), encoding="utf-8")
    assert main(["align", str(manifest), str(tmp_path / "out.srt")]) == 0
    assert load(tmp_path / "out.srt")[0].end == 800
