import csv
import io
import json
from dataclasses import asdict

import pytest

from threadstudio.captions import Cue, save
from threadstudio.captions.analytics import analyze
from threadstudio.captions.cli import main
from threadstudio.captions.report import to_csv, to_json, to_text


def test_no_nonfinite_values():
    stats = analyze([Cue(0, 0, "x")])
    assert "Mean cps: n/a" in to_text(stats)
    assert json.loads(to_json(stats)) == asdict(stats)
    rows = list(csv.DictReader(io.StringIO(to_csv(stats))))
    assert len(rows) == 1
    assert rows[0]["mean_cps"] == ""
    assert rows[0]["fast_count"] == "1"


@pytest.mark.parametrize("ext", ["srt", "vtt", "json"])
def test_analyze_inputs_and_formats(tmp_path, capsys, ext):
    source = save([Cue(0, 1000, "Xin chào")], tmp_path / f"in.{ext}")
    args = ["analyze", str(source)]
    assert main(args) == 0
    assert "Word count: 2" in capsys.readouterr().out
    assert main(args + ["--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["word_count"] == 2
    out = tmp_path / "metrics.csv"
    assert main(args + ["--format", "csv", "-o", str(out)]) == 0
    assert capsys.readouterr().out == ""
    with out.open(encoding="utf-8", newline="") as f:
        assert next(csv.DictReader(f))["word_count"] == "2"


def test_prevent_source_overwrite(tmp_path, capsys):
    source = save([Cue(0, 1000, "hi")], tmp_path / "x.json")
    original = source.read_bytes()
    assert main(["analyze", str(source), "-o", str(source)]) == 2
    assert "overwrite" in capsys.readouterr().err
    assert source.read_bytes() == original


@pytest.mark.parametrize("data", [None, "invalid", "00:00:01,100 -->"])
def test_missing_or_malformed_source(tmp_path, capsys, data):
    source = tmp_path / "x.srt"
    if data is not None:
        source.write_text(data, encoding="utf-8")
    out = tmp_path / "report.json"
    assert main(["analyze", str(source), "--format", "json", "-o", str(out)]) == 2
    assert "analyze:" in capsys.readouterr().err
    assert not out.exists()
