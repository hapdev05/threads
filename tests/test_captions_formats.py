import json

import pytest

from threadstudio.captions import Cue, detect_format, dumps, load, loads, save
from threadstudio.captions.jsonio import cues_from_json, cues_to_json


def test_json_round_trip():
    cues = [Cue(0, 1000, "chào", meta={"speaker": "an"}), Cue(1000, 2000, "bạn")]
    text = cues_to_json(cues)
    assert json.loads(text)["version"] == 1
    assert cues_from_json(text) == [c.copy(index=i) for i, c in enumerate(cues, 1)]
    assert cues_from_json([{"start": 1, "end": 2, "text": "x"}])[0].text == "x"
    with pytest.raises(ValueError):
        cues_from_json({"version": 99, "cues": []})


@pytest.mark.parametrize(
    "text, name, expected",
    [
        ("WEBVTT\n", None, "vtt"),
        ("[Script Info]\n", None, "ass"),
        ('{"cues": []}', None, "json"),
        ("1\n00:00:00,000 --> 00:00:01,000\nx", None, "srt"),
        ("", "clip.VTT", "vtt"),
    ],
)
def test_detect_format(text, name, expected):
    assert detect_format(text, name) == expected


def test_save_and_load(tmp_path):
    cues = [Cue(0, 1500, "một"), Cue(2000, 3000, "hai")]
    for ext in ("srt", "vtt", "json"):
        path = save(cues, tmp_path / "out" / f"sub.{ext}")
        assert [c.text for c in load(path)] == ["một", "hai"]
    save(cues, tmp_path / "sub.ass")
    with pytest.raises(ValueError):
        load(tmp_path / "sub.ass")
    assert loads(dumps(cues, "vtt"))[1].start == 2000
