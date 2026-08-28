import pytest

from threadstudio.captions import Cue
from threadstudio.captions.vtt import parse_vtt, write_vtt

SAMPLE = """WEBVTT - demo

NOTE this is a comment

intro
00:01.000 --> 00:02.500 align:center line:80%
Hello <b>world</b>

00:00:03.000 --> 00:00:04.000
Second
"""


def test_parse_vtt():
    cues = parse_vtt(SAMPLE)
    assert [c.text for c in cues] == ["Hello <b>world</b>", "Second"]
    assert cues[0].meta == {"id": "intro", "settings": "align:center line:80%"}
    assert cues[0].start == 1000


def test_parse_vtt_requires_header():
    with pytest.raises(ValueError):
        parse_vtt("00:01.000 --> 00:02.000\nhi")


def test_vtt_round_trip():
    cues = parse_vtt(SAMPLE)
    again = parse_vtt(write_vtt(cues))
    assert [(c.start, c.end, c.text, c.meta) for c in again] == [
        (c.start, c.end, c.text, c.meta) for c in cues
    ]
    assert write_vtt([Cue(0, 10, "x")]).startswith("WEBVTT\n\n00:00:00.000 --> 00:00:00.010")
