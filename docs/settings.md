# Manage Threads Studio settings

Close the desktop app first so it cannot save over your changes. Run these commands
from the project root with Python 3.10 or newer. For an editable checkout without
an installation, set `$env:PYTHONPATH = "src"` in PowerShell or
`export PYTHONPATH=src` in bash.

## Try a separate workspace

```powershell
python -m threadstudio.settings --config user_data/demo.json reset --yes
python -m threadstudio.settings --config user_data/demo.json save-profile Studio
python -m threadstudio.settings --config user_data/demo.json list-profiles
python -m threadstudio.settings --config user_data/demo.json load-profile Studio --yes
```

Omit `--config` to use the desktop app's `user_data/settings.json`. The desktop
app loads changes at its next start. Named profiles are separate from the app's
existing creative presets. Use letters, numbers, underscores and hyphens, up to
60 characters. Saving a profile requires a new name.

## Check and recover local settings

```powershell
python -m threadstudio.settings check
python -m threadstudio.settings backup
python -m threadstudio.settings reset --yes
python -m threadstudio.settings restore --yes
```

- The app fills missing fields and logs invalid field names while retaining
  valid values. The management commands reject invalid known fields before saving.
- The check reports missing media directories, missing optional files with a
  configured path and an existing output path that is a file. It does not create
  directories. Run the desktop app first to initialize sample media.
- A backup contains **private settings, including the API key**, in plain JSON
  next to the active file with an added `.bak` extension. Keep it local.
  Only one backup is retained. Back up separately for longer retention.
- Reset, import and load-profile replace the backup with the current validated
  settings before changing an existing file. Reset also clears local credentials.
  Restore replaces the active file with the backup and keeps that backup.
  If the active file is corrupt, restore a good backup or move the damaged file
  aside before initializing a new one.
- Exit codes are 0 for success, 1 for path issues and 2 for command, data or
  file errors. Each settings file is written via a temporary file and replaced
  after a successful flush.

## Transfer preferences

```powershell
python -m threadstudio.settings export preferences.json
python -m threadstudio.settings import preferences.json --yes
```

Exports use a version 1 JSON envelope with a preferences object. Pick an unused
filename. The portable fields are theme, comment and voice options, review and
render preferences, concurrency, layout and audio mix. Existing machine-specific
settings, credentials, output and media folders, voice samples, reference text,
endpoints and the preset list stay local. Inspect custom voice IDs before sharing.
A partial import retains unspecified top-level settings. A supplied layout replaces
the layout as a unit. To modify an individual layout value, edit a complete export.

## Tests

```powershell
python -m pytest -q tests/test_config.py tests/test_settings_store.py
```
