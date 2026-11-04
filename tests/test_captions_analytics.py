import unicodedata

from threadstudio.captions import Cue
from threadstudio.captions.analytics import analyze
from threadstudio.captions.validate import Rules


def test_empty_track():
    stats = analyze([])
    assert stats.cue_count == stats.total_duration_ms == stats.gap_count == 0
    assert stats.quality_percent is stats.mean_cps is stats.mean_duration_ms is None


def test_vietnamese_generator_and_durations():
    track = [Cue(0, 1000, "Xin\nchào"), Cue(1500, 3500, "bạn")]
    stats = analyze(iter(track))
    assert (stats.word_count, stats.character_count) == (3, 10)
    assert (stats.total_duration_ms, stats.mean_duration_ms) == (3000, 1500)
    assert stats.mean_cps == 4.25
    assert stats.quality_percent == 100


def test_repeats_ignore_case_whitespace_and_unicode_composition():
    texts = ["Xin  chào", "   ", "xin\nchào", unicodedata.normalize("NFD", "XIN CHÀO"), ""]
    stats = analyze(Cue(i * 1000, i * 1000 + 1000, s) for i, s in enumerate(texts))
    assert stats.duplicate_count == 2
    assert stats.empty_count == 2


def test_nested_unsorted_tracks_and_gaps():
    track = [Cue(5000, 6000, "a"), Cue(0, 4000, "b"), Cue(1000, 2000, "c"),
             Cue(4500, 4500, "d"), Cue(6000, 7100, "e"), Cue(7500, 9000, "f")]
    original = [cue.copy() for cue in track]
    stats = analyze(track)
    assert (stats.gap_count, stats.total_gap_ms, stats.longest_gap_ms) == (2, 1400, 1000)
    assert track == original


def test_multiple_violations_count_once():
    stats = analyze([Cue(0, 0, "x" * 60), Cue(0, 1000, "ok")])
    assert stats.fast_count == stats.flagged_count == 1
    assert stats.mean_cps == 2
    assert stats.quality_percent == 50


def test_custom_speed_threshold():
    cues = [Cue(0, 1000, "abcd")]
    assert analyze(cues, Rules(max_cps=4)).fast_count == 0
    strict = analyze(cues, Rules(max_cps=3))
    assert strict.fast_count == 1
    assert strict.quality_percent == 0
