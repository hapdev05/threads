import pytest

from threadstudio.captions import Cue
from threadstudio.captions.timing import clamp, reindex, scale, shift


def make():
    return [Cue(0, 1000, "a"), Cue(1500, 2500, "b"), Cue(4000, 6000, "c")]


def test_shift_and_clamp_negative():
    moved = shift(make(), -1200)
    assert [(c.start, c.end) for c in moved] == [(0, 0), (300, 1300), (2800, 4800)]


def test_scale():
    assert [(c.start, c.end) for c in scale(make(), 2)][1] == (3000, 5000)
    with pytest.raises(ValueError):
        scale(make(), 0)


def test_clamp_and_reindex():
    clipped = reindex(clamp(make(), 5000))
    assert [(c.index, c.end) for c in clipped] == [(1, 1000), (2, 2500), (3, 5000)]
    assert len(clamp(make(), 1500)) == 1


from threadstudio.captions.timing import fix_overlaps, merge_short, split_long


def test_merge_short_joins_flashes():
    cues = [Cue(0, 300, "Ừ"), Cue(350, 1500, "đúng rồi"), Cue(3000, 4000, "tiếp")]
    merged = merge_short(cues)
    assert [c.text for c in merged] == ["Ừ đúng rồi", "tiếp"]
    assert (merged[0].start, merged[0].end) == (0, 1500)


def test_split_long_keeps_bounds():
    text = " ".join(["word"] * 40)
    parts = split_long([Cue(1000, 9000, text)], max_chars=50)
    assert len(parts) > 1
    assert parts[0].start == 1000 and parts[-1].end == 9000
    assert all(len(p.text) <= 50 for p in parts)
    assert all(a.end == b.start for a, b in zip(parts, parts[1:]))


def test_fix_overlaps():
    cues = [Cue(2000, 3000, "b"), Cue(0, 2500, "a")]
    fixed = fix_overlaps(cues, min_gap_ms=100)
    assert [c.text for c in fixed] == ["a", "b"]
    assert fixed[0].end == 1900
