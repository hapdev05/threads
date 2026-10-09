from threadstudio.captions import Cue, load, save
from threadstudio.captions.cli import main


def test_convert_and_shift(tmp_path, capsys):
    src = save([Cue(1000, 2000, "xin chào")], tmp_path / "a.srt")
    assert main(["convert", str(src), str(tmp_path / "a.vtt")]) == 0
    assert "wrote 1 cues" in capsys.readouterr().out
    assert main(["shift", str(tmp_path / "a.vtt"), "--ms", "500"]) == 0
    assert load(tmp_path / "a.vtt")[0].start == 1500


def test_validate_exit_code(tmp_path, capsys):
    bad = save([Cue(0, 100, "nhanh quá nhanh quá")], tmp_path / "bad.srt")
    assert main(["validate", str(bad)]) == 1
    assert "too_short" in capsys.readouterr().out
