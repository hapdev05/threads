import json
import logging
from pathlib import Path

import pytest

from threadstudio.core.config import AppSettings
from threadstudio.core.settings_store import SettingsStore
from threadstudio.settings import main


@pytest.fixture
def store(tmp_path):
    result = SettingsStore(tmp_path / "local" / "settings.json")
    active = AppSettings.defaults()
    active.theme = "light"
    active.gemini_api_key = "private-test-placeholder"
    active.vieneu_clone_ref_text = "local transcript"
    active.output_root = str(tmp_path / "future")
    active.save(result.path)
    return result


def test_missing_config_initialized(tmp_path):
    path = tmp_path / "nested" / "settings.json"
    assert AppSettings.load(path) == AppSettings.defaults()
    assert path.is_file()
    assert AppSettings.load(path) == AppSettings.defaults()


@pytest.mark.parametrize("bad", [None, False, "hello", []])
def test_wrong_root_type_returns_defaults(bad):
    assert AppSettings.from_dict(bad) == AppSettings.defaults()


@pytest.mark.parametrize("bad", [0, True, -1, 6.5, 26, "oops", float("inf"), float("nan")])
def test_invalid_fields_preserve_other_values(bad):
    raw = {"max_comments": bad, "theme": "light", "max_ai_workers": "9"}
    cfg = AppSettings.from_dict(raw)
    assert (cfg.theme, cfg.max_ai_workers, cfg.max_comments) == ("light", 9, 6)
    with pytest.raises(ValueError, match="max_comments"):
        AppSettings.from_dict(raw, strict=True)


def test_nested_validation_and_no_secret_in_logs(caplog):
    cfg = AppSettings.from_dict({
        "gemini_api_key": ["never-print-this"], "prefer_nvenc": "false",
        "layout": {"card_scale_pct": 200, "card_theme": "dark"},
        "media": {"sfx_volume_pct": 101, "bgm_enabled": False},
        "presets": [None, {"name": "Bản A", "voice_speed": 0, "layout": None}],
    })
    assert cfg.gemini_api_key == "" and cfg.prefer_nvenc is True
    assert cfg.layout.card_scale_pct == 108 and cfg.layout.card_theme == "dark"
    assert cfg.media.sfx_volume_pct == 40 and cfg.media.bgm_enabled is False
    assert cfg.presets[0].name == "Bản A" and cfg.presets[0].voice_speed == 1.2
    assert "never-print-this" not in caplog.text
    assert "presets[1].voice_speed" in caplog.text


def test_defaults_do_not_share_mutable_values():
    first = AppSettings.defaults()
    first.presets[0].selected_voices.clear()
    assert AppSettings.defaults().presets[0].selected_voices


def test_atomic_failure_preserves_previous_file(store, monkeypatch):
    original = store.path.read_bytes()

    def fail(*args):
        raise OSError("disk error")

    monkeypatch.setattr("threadstudio.core.config.os.replace", fail)
    with pytest.raises(OSError):
        AppSettings.defaults().save(store.path)
    assert store.path.read_bytes() == original
    assert not list(store.path.parent.glob(".settings-*"))


def test_reset_backup_restore(store):
    original = store.read()
    store.reset()
    assert store.read() == AppSettings.defaults()
    assert store.backup_path.exists()
    store.path.write_text("{", encoding="utf-8")
    store.restore()
    assert store.read() == original


def test_broken_settings_cannot_replace_good_backup(store):
    store.backup()
    saved = store.backup_path.read_bytes()
    store.path.write_text('{"max_comments": -1}', encoding="utf-8")
    with pytest.raises(ValueError):
        store.backup()
    assert saved == store.backup_path.read_bytes()


def test_bad_snapshot_does_not_replace_settings(store):
    original = store.path.read_bytes()
    store.backup_path.write_text('{"version": 1, "settings": {}}', encoding="utf-8")
    with pytest.raises(ValueError):
        store.restore()
    assert original == store.path.read_bytes()


def test_export_import_preserve_local_data(tmp_path, store):
    target = tmp_path / "portable.json"
    store.export(target)
    content = target.read_text(encoding="utf-8")
    assert all(v not in content for v in ("private-test-placeholder", "local transcript",
                                          "endpoint", "output_root", "bg_video_dir", "gemini_api_key"))
    with pytest.raises(FileExistsError):
        store.export(target)
    cfg = store.read()
    cfg.theme = "dark"
    cfg.gemini_api_key = "second-placeholder"
    cfg.media.bgm_dir = "music"
    cfg.save(store.path)
    store.import_file(target)
    updated = store.read()
    assert updated.theme == "light"
    assert updated.gemini_api_key == "second-placeholder"
    assert updated.media.bgm_dir == "music"
    store.restore()
    assert store.read() == cfg


@pytest.mark.parametrize("prefs", [{"gemini_api_key": "x"}, {"voice_speed": 99},
                                   {"media": {"sfx_dir": "elsewhere"}}, [], {}])
def test_invalid_import_is_non_destructive(store, tmp_path, prefs):
    original = store.path.read_bytes()
    src = tmp_path / "bad.json"
    src.write_text(json.dumps({"version": 1, "preferences": prefs}), encoding="utf-8")
    with pytest.raises(ValueError):
        store.import_file(src)
    assert original == store.path.read_bytes()
    assert not store.backup_path.exists()


def test_profiles(store):
    store.save_profile("Mặc_định")
    active = store.read()
    active.theme = "dark"
    active.save(store.path)
    store.save_profile("Dark")
    assert store.list_profiles() == ["Dark", "Mặc_định"]
    store.load_profile("Mặc_định")
    assert store.read().theme == "light"
    with pytest.raises(FileExistsError):
        store.save_profile("Dark")
    for name in ["../x", "a/b", "", "a" * 61]:
        with pytest.raises(ValueError):
            store.save_profile(name)


def test_cli_check_does_not_create_paths(store, tmp_path, caplog):
    args = ["--config", str(store.path)]
    settings = store.read()
    for field in ("bg_video_dir", "sub_video_dir", "bgm_dir", "sfx_dir"):
        setattr(settings.media, field, str(tmp_path))
    settings.save(store.path)
    assert main(args + ["check"]) == 0
    assert not Path(settings.output_root).exists()
    settings.capcut_device_json = str(tmp_path / "missing.json")
    settings.save(store.path)
    assert main(args + ["check"]) == 1
    assert "capcut_device_json" in caplog.text


def test_cli_confirmation_and_logs(store, caplog, capsys):
    args = ["--config", str(store.path)]
    with pytest.raises(SystemExit):
        main(args + ["reset"])
    assert store.read().theme == "light"
    assert main(args + ["save-profile", "A"]) == 0
    assert main(args + ["list-profiles"]) == 0
    assert "A" in capsys.readouterr().out
    assert main(args + ["reset", "--yes"]) == 0
    assert main(args + ["restore", "--yes"]) == 0
    assert store.read().theme == "light"
    store.path.write_text("{private-test-placeholder", encoding="utf-8")
    with caplog.at_level(logging.ERROR):
        assert main(args + ["backup"]) == 2
    assert "private-test-placeholder" not in caplog.text
