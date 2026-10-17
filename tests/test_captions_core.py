import pytest

from threadstudio.captions import Cue, format_timestamp, parse_timestamp


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("00:00:01,000", 1000),
        ("01:02:03,456", 3_723_456),
        ("02:03.5", 123_500),
        ("00:00:00.07", 70),
    ],
)
def test_parse_timestamp(raw, expected):
    assert parse_timestamp(raw) == expected


def test_parse_timestamp_rejects_garbage():
    with pytest.raises(ValueError):
        parse_timestamp("1 minute")


def test_format_timestamp_round_trip():
    for ms in (0, 999, 61_001, 3_600_000 * 12 + 5):
        assert parse_timestamp(format_timestamp(ms)) == ms
    assert format_timestamp(1500, ".") == "00:00:01.500"


def test_cue_validation_and_shift():
    with pytest.raises(ValueError):
        Cue(500, 100, "backwards")
    cue = Cue(1000, 2000, "hi", meta={"speaker": "a"})
    moved = cue.shifted(-1500)
    assert (moved.start, moved.end) == (0, 500)
    moved.meta["speaker"] = "b"
    assert cue.meta["speaker"] == "a"



def test_public_api_is_importable():
    import threadstudio.captions as captions

    assert captions.__version__
    missing = [name for name in captions.__all__ if not hasattr(captions, name)]
    assert missing == []
