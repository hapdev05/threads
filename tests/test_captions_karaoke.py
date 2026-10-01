import pytest

from threadstudio.captions import Cue
from threadstudio.captions.ass import write_ass
from threadstudio.captions.karaoke import (
    Word,
    distribute_words,
    from_tts_durations,
    to_ass_karaoke,
    words_for,
)


def test_distribute_words_covers_cue():
    words = distribute_words(Cue(1000, 3000, "một hai ba"))
    assert [w.text for w in words] == ["một", "hai", "ba"]
    assert words[0].start == 1000 and words[-1].end == 3000
    assert all(a.end == b.start for a, b in zip(words, words[1:]))


def test_tts_durations_are_rescaled():
    words = from_tts_durations(Cue(0, 1000, "a b"), [300, 100])
    assert (words[0].end, words[1].end) == (750, 1000)
    with pytest.raises(ValueError):
        from_tts_durations(Cue(0, 1000, "a b"), [1])


def test_karaoke_ass():
    assert to_ass_karaoke([Word("hi", 0, 250), Word("yo", 250, 500)]) == "{\\k25}hi {\\k25}yo"
    cue = Cue(0, 1000, "a b", meta={"words": [["a", 0, 400], ["b", 400, 1000]]})
    assert words_for(cue)[1] == Word("b", 400, 1000)
    assert "{\\k40}a {\\k60}b" in write_ass([cue], karaoke=True)
