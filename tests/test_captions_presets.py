import pytest

from threadstudio.captions import Cue
from threadstudio.captions.ass import write_ass
from threadstudio.captions.presets import PRESETS, canvas_for, get_preset


def test_get_preset_returns_copy():
    style = get_preset("TikTok", size=80)
    assert style.size == 80
    assert PRESETS["tiktok"].size == 72


def test_unknown_preset():
    with pytest.raises(KeyError):
        get_preset("myspace")


def test_landscape_canvas():
    width, height = canvas_for("landscape")
    out = write_ass([Cue(0, 1000, "hi")], get_preset("landscape"), width, height)
    assert "PlayResX: 1920" in out
    assert "Style: Landscape,Arial,48," in out
