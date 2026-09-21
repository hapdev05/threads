from threadstudio.captions import Cue
from threadstudio.captions.validate import Rules, chars_per_second, validate


def codes(cues, **rules):
    return [(i.index, i.code) for i in validate(cues, Rules(**rules))]


def test_clean_cue_has_no_issues():
    assert codes([Cue(0, 2000, "Xin chào")]) == []


def test_detects_problems():
    cues = [
        Cue(0, 300, "quá nhanh quá nhanh quá nhanh"),
        Cue(200, 9000, "a\nb\nc"),
        Cue(9000, 10000, "   "),
    ]
    found = codes(cues)
    assert (1, "too_short") in found and (1, "fast") in found
    assert (2, "overlap") in found and (2, "too_long") in found
    assert (2, "too_many_lines") in found
    assert (3, "empty") in found


def test_wide_and_cps():
    assert (1, "wide") in codes([Cue(0, 5000, "x" * 50)])
    assert chars_per_second(Cue(0, 2000, "abcd")) == 2.0
    assert chars_per_second(Cue(0, 0, "")) == 0.0
