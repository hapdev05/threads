import pytest

from threadstudio.captions import Cue
from threadstudio.captions.ass import AssStyle, format_ass_time, hex_to_ass, write_ass


def test_hex_to_ass():
    assert hex_to_ass("#FF8800") == "&H000088FF"
    assert hex_to_ass("#000000", 0x80) == "&H80000000"
    with pytest.raises(ValueError):
        hex_to_ass("#FFF")


def test_format_ass_time():
    assert format_ass_time(3_723_456) == "1:02:03.46"
    assert format_ass_time(0) == "0:00:00.00"


def test_write_ass():
    out = write_ass([Cue(1000, 2000, "dòng 1\n{dòng} 2")], AssStyle(font="Be Vietnam Pro"))
    assert "PlayResY: 1920" in out
    assert "Style: Default,Be Vietnam Pro,64," in out
    assert out.rstrip().endswith("Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,dòng 1\\N(dòng) 2")
