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


from threadstudio.captions.batch import convert_dir, find_subtitles
from threadstudio.captions.timing import shift


def test_convert_dir(tmp_path):
    src = tmp_path / "src"
    save([Cue(0, 1000, "a")], src / "ep1.srt")
    save([Cue(0, 1000, "b")], src / "season" / "ep2.vtt")
    (src / "broken.srt").write_text("1\nnope\n", encoding="utf-8")
    assert len(find_subtitles(src)) == 3
    results = convert_dir(src, tmp_path / "out", "json", transform=lambda c: shift(c, 250))
    ok = {r.source.name: r for r in results if r.ok}
    assert set(ok) == {"ep1.srt", "ep2.vtt"}
    assert load(tmp_path / "out" / "season" / "ep2.json")[0].start == 250


def test_cli_batch_and_burn(tmp_path, capsys):
    save([Cue(0, 1000, "a")], tmp_path / "in" / "x.srt")
    assert main(["batch", str(tmp_path / "in"), str(tmp_path / "out"), "--to", "vtt"]) == 0
    assert (tmp_path / "out" / "x.vtt").exists()
    assert main(["burn", "v.mp4", "s.ass", "o.mp4", "--encoder", "h264_nvenc", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "h264_nvenc" in out and "ass=" in out



def test_convert_with_preset(tmp_path, capsys):
    src = save([Cue(0, 1000, "xin chào")], tmp_path / "p.srt")
    assert main(["convert", str(src), str(tmp_path / "p.ass"), "--preset", "tiktok", "--karaoke"]) == 0
    text = (tmp_path / "p.ass").read_text(encoding="utf-8")
    assert "Style: TikTok,Be Vietnam Pro,72," in text
    assert "{\\k" in text
    assert main(["convert", str(src), str(tmp_path / "p.vtt"), "--preset", "tiktok"]) == 2
