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
