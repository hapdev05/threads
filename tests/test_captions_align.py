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
