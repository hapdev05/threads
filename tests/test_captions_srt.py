import pytest

from threadstudio.captions.srt import parse_srt, write_srt

SAMPLE = """\ufeff1
00:00:01,000 --> 00:00:02,500
Xin chào các bạn

2
00:00:03,000 --> 00:00:05,000 X1:10 X2:20
Dòng một
Dòng hai
"""


def test_parse_srt_basic():
    cues = parse_srt(SAMPLE.replace("\n", "\r\n"))
    assert len(cues) == 2
    assert cues[0].text == "Xin chào các bạn"
    assert (cues[1].start, cues[1].end) == (3000, 5000)
    assert cues[1].text == "Dòng một\nDòng hai"


def test_parse_srt_without_index():
    cues = parse_srt("00:00:01,000 --> 00:00:02,000\nhello\n")
    assert cues[0].index == 1


def test_parse_srt_malformed():
    with pytest.raises(ValueError):
        parse_srt("1\nnot a time line\n")


def test_srt_round_trip():
    cues = parse_srt(SAMPLE)
    assert parse_srt(write_srt(cues)) == cues
    assert write_srt([]) == ""
